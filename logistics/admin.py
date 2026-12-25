"""Admin configuration for the logistics app.

Storage locations are a register of the institution, not project data, so
these admins use plain model-level permissions like the laboratory catalog
(laboratory/admin.py): every role may view, the "Laboratory" group edits.

Custody events are append-only (#360): their admin only lists them, and
events are recorded through the actions on the sample, core section and
storage location changelists.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from django.contrib import admin
from django.db.models import OuterRef, Q, Subquery
from django.urls import reverse
from django.utils.html import format_html, format_html_join
from unfold.admin import ModelAdmin, TabularInline
from unfold.contrib.filters.admin import (
    BooleanRadioFilter,
    ChoicesDropdownFilter,
)
from unfold.decorators import display

from field_data.models import CoreSection, Sample
from prototype.access import accessible_projects, is_superuser
from prototype.middleware import get_current_user
from prototype.mixins import AUDIT_READONLY_FIELDS, HideAuditFieldsOnAddMixin

from . import (
    choices,
    order_admin,  # noqa: F401  # registers OrderAdmin
)
from .custody_admin import CustodyActionsMixin, CustodyHistoryInline
from .models import CustodyEvent, StorageLocation

if TYPE_CHECKING:
    from django.db.models import Model, QuerySet
    from django.http import HttpRequest
    from django.utils.safestring import SafeString

    from prototype.mixins import AuthenticatedHttpRequest

# How many stored objects the contents field lists by name.
_LISTED_CONTENTS = 20


class StorageLocationChildInline(TabularInline):
    """Places and containers directly inside a storage location."""

    model = StorageLocation
    fk_name = "parent"
    extra = 0
    fields = ["code", "label", "kind", "conditions", "active"]
    show_change_link = True
    verbose_name = "content"
    verbose_name_plural = "contents: places and containers"


class ContainerCustodyInline(CustodyHistoryInline):
    """Custody history of a box, core tray or bag."""

    fk_name = "container"


class StorageLocationAdmin(
    HideAuditFieldsOnAddMixin, CustodyActionsMixin, ModelAdmin
):
    """Admin for the register of storage places and containers."""

    custody_subject = "container"
    actions = ["move_to_storage"]

    change_form_show_cancel_button = True
    list_fullwidth = True
    list_display = [
        "code",
        "path",
        "kind",
        "custody_status",
        "conditions",
        "active",
    ]
    list_filter = [
        ("kind", ChoicesDropdownFilter),
        ("custody_status", ChoicesDropdownFilter),
        ("active", BooleanRadioFilter),
    ]
    list_filter_sheet = False
    list_filter_submit = True
    search_fields = ["code", "label"]
    autocomplete_fields = ["parent"]
    readonly_fields = ["custody_status", "stored_here", *AUDIT_READONLY_FIELDS]
    inlines = [StorageLocationChildInline, ContainerCustodyInline]
    fieldsets = (
        (
            None,
            {
                "fields": (
                    ("code", "kind"),
                    "label",
                    ("parent", "custody_status"),
                    "conditions",
                    "active",
                    "stored_here",
                    ("created_by", "created_at"),
                    ("updated_by", "modified_at"),
                ),
            },
        ),
    )

    def get_queryset(self, request: HttpRequest) -> QuerySet[StorageLocation]:
        """Fetch parents and the latest event's organisation along."""
        latest_organisation = (
            CustodyEvent.objects.filter(container=OuterRef("pk"))
            .order_by("-at", "-id")
            .values("organisation__name")[:1]
        )
        # ModelAdmin is unparameterised here, so mypy sees Any without the
        # annotation.
        queryset: QuerySet[StorageLocation] = (
            super()
            .get_queryset(request)
            .select_related("parent__parent__parent")
            .annotate(latest_organisation=Subquery(latest_organisation))
        )
        return queryset

    def get_inlines(
        self, request: HttpRequest, obj: StorageLocation | None
    ) -> list[Any]:
        """Show the custody history on containers only."""
        inlines = list(super().get_inlines(request, obj))
        if obj is None or not obj.is_container:
            inlines.remove(ContainerCustodyInline)
        return inlines

    def custody_subjects(
        self, request: AuthenticatedHttpRequest, queryset: QuerySet[Any]
    ) -> list[Any]:
        """Only containers move as a whole; places stay where they are."""
        return [
            obj
            for obj in super().custody_subjects(request, queryset)
            if obj.is_container
        ]

    @display(description="Path")
    def path(self, obj: StorageLocation) -> str:
        """Return the full path of labels from the top-level place.

        A container away from the institution keeps its last place (#408),
        so the path names where it is now as well.
        """
        organisation = getattr(obj, "latest_organisation", None)
        if organisation and obj.custody_status == choices.AT_EXTERNAL:
            return f"{obj} (at {organisation})"
        if organisation and obj.custody_status == choices.RETURNED_TO_OWNER:
            return f"{obj} (returned to {organisation})"
        return str(obj)

    @display(description="Stored here")
    def stored_here(self, obj: StorageLocation) -> SafeString | str:
        """List the samples and core sections stored directly here.

        Only those of projects the user may view are named; the others are
        counted, so a shelf does not look emptier than it is.
        """
        if obj.pk is None:
            return "-"
        user = get_current_user()
        parts = [
            _contents_html(user, Sample, obj, "sample"),
            _contents_html(user, CoreSection, obj, "core section"),
        ]
        shown = [part for part in parts if part]
        if not shown:
            return "Nothing is stored directly here."
        return format_html_join("", "<p>{}</p>", ((part,) for part in shown))


def _visible_to(user: object, model: type[Model]) -> Q:
    """Filter for the rows of *model* in projects *user* may view."""
    project_ids = accessible_projects(user).values_list("id", flat=True)
    if model is Sample:
        return Q(project_id__in=project_ids) | Q(
            location__project_id__in=project_ids
        )
    return Q(location__project_id__in=project_ids)


def _contents_html(
    user: object,
    model: type[Sample | CoreSection],
    location: StorageLocation,
    noun: str,
) -> SafeString | str:
    """Links to the visible objects stored at *location*, others counted."""
    stored = model.objects.filter(current_storage=location)
    if not is_superuser(user):
        stored_visible = stored.filter(_visible_to(user, model))
    else:
        stored_visible = stored
    visible = stored_visible.select_related("location").order_by("pk")
    hidden = stored.count() - visible.count()
    opts = model._meta
    links = format_html_join(
        ", ",
        '<a href="{}">{}</a>',
        (
            (
                reverse(
                    f"admin:{opts.app_label}_{opts.model_name}_change",
                    args=[item.pk],
                ),
                item,
            )
            for item in visible[:_LISTED_CONTENTS]
        ),
    )
    more = visible.count() - _LISTED_CONTENTS
    pieces = []
    if links:
        pieces.append(format_html("{}s: {}", noun.capitalize(), links))
    if more > 0:
        pieces.append(format_html("and {} more", more))
    if hidden:
        pieces.append(format_html("{} {}(s) of other projects", hidden, noun))
    return format_html_join(" ", "{}", ((piece,) for piece in pieces))


class CustodyEventAdmin(ModelAdmin):
    """Read-only list of all custody events the user may see."""

    list_fullwidth = True
    list_display = [
        "at",
        "kind",
        "subject_display",
        "to_storage",
        "organisation",
        "by",
        "created_by",
    ]
    list_filter = [("kind", ChoicesDropdownFilter)]
    list_filter_sheet = False
    list_filter_submit = True
    search_fields = [
        "sample__identifier",
        "core_section__identifier",
        "container__code",
        "note",
    ]
    date_hierarchy = "at"

    def get_queryset(self, request: HttpRequest) -> QuerySet[CustodyEvent]:
        """Events of visible samples and sections, and of all containers."""
        queryset: QuerySet[CustodyEvent] = (
            super()
            .get_queryset(request)
            .select_related(
                "sample",
                "core_section__location",
                "container",
                "to_storage__parent__parent__parent",
                "organisation",
                "by",
                "created_by",
            )
        )
        if is_superuser(request.user):
            return queryset
        project_ids = accessible_projects(request.user).values_list(
            "id", flat=True
        )
        return queryset.filter(
            Q(sample__project_id__in=project_ids)
            | Q(sample__location__project_id__in=project_ids)
            | Q(core_section__location__project_id__in=project_ids)
            | Q(container__isnull=False)
        )

    @display(description="Subject")
    def subject_display(self, obj: CustodyEvent) -> str:
        """The sample, core section or container."""
        return str(obj.subject)

    def has_add_permission(self, request: HttpRequest) -> bool:  # noqa: ARG002  # Django signature
        """Events are recorded through the changelist actions."""
        return False

    def has_change_permission(
        self,
        request: HttpRequest,  # noqa: ARG002  # Django signature
        obj: CustodyEvent | None = None,  # noqa: ARG002  # Django signature
    ) -> bool:
        """Append-only: a correction is a new event."""
        return False

    def has_delete_permission(
        self,
        request: HttpRequest,  # noqa: ARG002  # Django signature
        obj: CustodyEvent | None = None,  # noqa: ARG002  # Django signature
    ) -> bool:
        """Append-only: a correction is a new event."""
        return False


admin.site.register(StorageLocation, StorageLocationAdmin)
admin.site.register(CustodyEvent, CustodyEventAdmin)
