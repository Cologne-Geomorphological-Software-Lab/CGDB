"""Admin parts for custody events, shared by field_data and logistics.

The sample, core section and storage location admins mix these in: the
read-only history (a tab, or a table for the sample's Custody tab), the
storage filter and the actions that record custody events (#360). Every action writes through
logistics.services.record_custody_event().
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar, cast

from django import forms
from django.contrib import admin, messages
from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
from django.contrib.admin.utils import display_for_field
from django.core.exceptions import ValidationError
from django.template.loader import render_to_string
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from unfold.admin import TabularInline
from unfold.contrib.filters.admin import DropdownFilter
from unfold.decorators import display
from unfold.widgets import (
    UnfoldAdminSelectWidget,
    UnfoldAdminSplitDateTimeWidget,
    UnfoldAdminTextareaWidget,
)

from prototype.models import Researcher

from .models import CustodyEvent, StorageLocation
from .services import record_custody_event

if TYPE_CHECKING:
    from django.db.models import Field, Model, QuerySet
    from django.http import HttpRequest, HttpResponse
    from django.utils.safestring import SafeString

    from prototype.mixins import AuthenticatedHttpRequest

# Storage paths are three levels deep in practice (building › room › shelf
# › box); fetching them along keeps __str__ from querying per row.
STORAGE_PATH = "current_storage__parent__parent__parent"


def storage_choices() -> QuerySet[StorageLocation]:
    """Active storage locations with their parents, for dropdowns."""
    return StorageLocation.objects.filter(active=True).select_related(
        "parent__parent__parent"
    )


# The history's columns and order, in the inline and in the sample's table.
# "with_container" is not a field: it comes from the event's via (#408).
_HISTORY_FIELDS = ("at", "kind", "to_storage", "organisation", "by", "note")
_HISTORY_COLUMNS = (
    *_HISTORY_FIELDS[:2],
    "with_container",
    *_HISTORY_FIELDS[2:],
)
_WITH_CONTAINER = "With container"
_HISTORY_ORDER = ("-at", "-id")
_HISTORY_RELATED = (
    "to_storage__parent__parent__parent",
    "organisation",
    "by",
    "via__container",
)


def with_container(event: CustodyEvent) -> SafeString | str:
    """Link to the container whose event this one repeats, or "-"."""
    if event.via is None or event.via.container is None:
        return "-"
    container = event.via.container
    return format_html(
        '<a href="{}">{}</a>',
        reverse("admin:logistics_storagelocation_change", args=[container.pk]),
        container.label,
    )


class CustodyHistoryInline(TabularInline):
    """Read-only custody history; subclasses set fk_name."""

    model = CustodyEvent
    tab = True
    extra = 0
    verbose_name = "custody event"
    verbose_name_plural = "custody history"
    fields = _HISTORY_COLUMNS
    readonly_fields = _HISTORY_COLUMNS
    ordering = _HISTORY_ORDER

    def get_queryset(self, request: HttpRequest) -> QuerySet[CustodyEvent]:
        """Fetch what the columns show along."""
        queryset: QuerySet[CustodyEvent] = (
            super().get_queryset(request).select_related(*_HISTORY_RELATED)
        )
        return queryset

    @display(description=_WITH_CONTAINER)
    def with_container(self, obj: CustodyEvent) -> SafeString | str:
        """Link to the container whose event this one repeats."""
        return with_container(obj)

    def has_add_permission(
        self,
        request: HttpRequest,  # noqa: ARG002  # Django signature
        obj: Model | None = None,  # noqa: ARG002  # Django signature
    ) -> bool:
        """Events are recorded through the changelist actions."""
        return False

    def has_change_permission(
        self,
        request: HttpRequest,  # noqa: ARG002  # Django signature
        obj: Model | None = None,  # noqa: ARG002  # Django signature
    ) -> bool:
        """Append-only: a correction is a new event."""
        return False

    def has_delete_permission(
        self,
        request: HttpRequest,  # noqa: ARG002  # Django signature
        obj: Model | None = None,  # noqa: ARG002  # Django signature
    ) -> bool:
        """Append-only: a correction is a new event."""
        return False


def custody_history_table(events: QuerySet[CustodyEvent]) -> str:
    """The read-only custody history as a table, newest first.

    The sample's page has a tab bar of its own, and Unfold drops inline tabs
    there, so the sample shows its history in a fieldset tab (#219) with the
    columns of CustodyHistoryInline.
    """
    # Concrete fields of the event, never reverse relations.
    fields = [
        cast("Field[Any, Any]", CustodyEvent._meta.get_field(name))
        for name in _HISTORY_FIELDS
    ]
    rows = events.select_related(*_HISTORY_RELATED).order_by(*_HISTORY_ORDER)
    headers = [str(field.verbose_name) for field in fields]
    headers.insert(2, _WITH_CONTAINER)
    table_rows = []
    for event in rows:
        cells: list[object] = [
            display_for_field(getattr(event, name), field, "-")
            for name, field in zip(_HISTORY_FIELDS, fields, strict=True)
        ]
        cells.insert(2, with_container(event))
        table_rows.append(cells)
    return render_to_string(
        "unfold/components/table.html",
        {"table": {"headers": headers, "rows": table_rows}},
    )


class StorageLocationFilter(DropdownFilter):
    """Filter by current storage location, including everything inside it."""

    title = "storage location"
    parameter_name = "storage"

    def lookups(
        self,
        request: HttpRequest,  # noqa: ARG002  # Django signature
        model_admin: admin.ModelAdmin[Any],  # noqa: ARG002  # Django signature
    ) -> list[tuple[str, str]]:
        """Offer every storage location by its full path."""
        locations = StorageLocation.objects.select_related(
            "parent__parent__parent"
        )
        return sorted(
            ((str(loc.pk), str(loc)) for loc in locations),
            key=lambda choice: choice[1],
        )

    def queryset(
        self,
        request: HttpRequest,  # noqa: ARG002  # Django signature
        queryset: QuerySet[Any],
    ) -> QuerySet[Any]:
        """Keep rows stored at the chosen location or anywhere inside it."""
        value = self.value()
        if not value:
            return queryset
        location = StorageLocation.objects.filter(pk=value).first()
        if location is None:
            return queryset.none()
        return queryset.filter(current_storage_id__in=location.subtree_ids())


class CustodyEventForm(forms.Form):
    """What the custody actions ask for; without storage for final kinds."""

    to_storage = forms.ModelChoiceField(
        queryset=StorageLocation.objects.none(),
        label="To",
        widget=UnfoldAdminSelectWidget,
    )
    at = forms.SplitDateTimeField(
        label="When",
        widget=UnfoldAdminSplitDateTimeWidget,
        help_text="When it happened, not when it is entered.",
    )
    by = forms.ModelChoiceField(
        queryset=Researcher.objects.all(),
        required=False,
        label="By",
        widget=UnfoldAdminSelectWidget,
        help_text="Who physically did it. Optional.",
    )
    note = forms.CharField(
        required=False,
        widget=UnfoldAdminTextareaWidget,
        help_text=(
            "Required for objects that were consumed, disposed or split:"
            " the reason for the further event."
        ),
    )

    def __init__(
        self, *args: object, needs_storage: bool = True, **kwargs: object
    ) -> None:
        """Offer active locations, or drop the field for final kinds."""
        kwargs.setdefault("initial", {"at": timezone.now()})
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        if needs_storage:
            self.fields["to_storage"].queryset = storage_choices()  # type: ignore[attr-defined]
        else:
            del self.fields["to_storage"]


class CustodyActionsMixin:
    """Actions that record custody events for the selected objects.

    The admin sets custody_subject to the CustodyEvent field its model
    fills ("sample", "core_section" or "container") and lists the actions
    it offers. Access follows has_change_permission: whoever may change an
    object may record an event for it.
    """

    custody_subject: ClassVar[str]

    @admin.action(description="Move to…", permissions=["change"])
    def move_to_storage(
        self,
        request: AuthenticatedHttpRequest,
        queryset: QuerySet[Any],
    ) -> HttpResponse | None:
        """Record "stored" (first time) or "moved" to a storage location."""
        return self._custody_action(
            request,
            queryset,
            action_name="move_to_storage",
            title="Move to a storage location",
            kind=None,
        )

    @admin.action(description="Mark consumed", permissions=["change"])
    def mark_consumed(
        self,
        request: AuthenticatedHttpRequest,
        queryset: QuerySet[Any],
    ) -> HttpResponse | None:
        """Record that the selected objects were used up."""
        return self._custody_action(
            request,
            queryset,
            action_name="mark_consumed",
            title="Mark consumed",
            kind=CustodyEvent.CONSUMED,
        )

    @admin.action(description="Mark disposed", permissions=["change"])
    def mark_disposed(
        self,
        request: AuthenticatedHttpRequest,
        queryset: QuerySet[Any],
    ) -> HttpResponse | None:
        """Record that the selected objects were disposed of."""
        return self._custody_action(
            request,
            queryset,
            action_name="mark_disposed",
            title="Mark disposed",
            kind=CustodyEvent.DISPOSED,
        )

    def custody_subjects(
        self, request: AuthenticatedHttpRequest, queryset: QuerySet[Any]
    ) -> list[Any]:
        """The selected objects the user may record events for."""
        return [
            obj
            for obj in queryset
            if self.has_change_permission(request, obj)  # type: ignore[attr-defined]
        ]

    def _custody_action(
        self,
        request: AuthenticatedHttpRequest,
        queryset: QuerySet[Any],
        *,
        action_name: str,
        title: str,
        kind: str | None,
    ) -> HttpResponse | None:
        """Show the form, then record one event per selected object.

        *kind* None means "Move to…": "stored" for an object without
        events, "moved" otherwise.
        """
        subjects = self.custody_subjects(request, queryset)
        skipped = queryset.count() - len(subjects)
        if not subjects:
            self.message_user(  # type: ignore[attr-defined]
                request,
                "You have no permission to record custody events for the"
                " selected objects.",
                messages.WARNING,
            )
            return None
        needs_storage = kind is None
        if "_apply_custody" in request.POST:
            form = CustodyEventForm(request.POST, needs_storage=needs_storage)
            if form.is_valid():
                self._record_for_all(
                    request, subjects, kind, form.cleaned_data
                )
                if skipped:
                    self.message_user(  # type: ignore[attr-defined]
                        request,
                        f"{skipped} selected object(s) skipped: no"
                        " permission to change them.",
                        messages.WARNING,
                    )
                return None
        else:
            form = CustodyEventForm(needs_storage=needs_storage)
        return TemplateResponse(
            request,
            "admin/action_form.html",
            {
                **self.admin_site.each_context(request),  # type: ignore[attr-defined]
                "title": title,
                "intro": (
                    f"Record a custody event for each of {len(subjects)}"
                    " selected object(s)."
                ),
                "objects": subjects,
                "apply_name": "_apply_custody",
                "submit_label": "Record",
                "action_name": action_name,
                "form": form,
                "action_checkbox_name": ACTION_CHECKBOX_NAME,
                "opts": self.model._meta,  # type: ignore[attr-defined]
                "media": self.media + form.media,  # type: ignore[attr-defined]
            },
        )

    def _record_for_all(
        self,
        request: AuthenticatedHttpRequest,
        subjects: list[Any],
        kind: str | None,
        data: dict[str, Any],
    ) -> None:
        """Record the event for each subject and report the result."""
        recorded = 0
        for subject in subjects:
            event_kind = kind or self._move_kind(subject)
            try:
                record_custody_event(
                    kind=event_kind,
                    to_storage=data.get("to_storage"),
                    at=data["at"],
                    by=data["by"],
                    note=data["note"],
                    **{self.custody_subject: subject},
                )
            except ValidationError as exc:
                self.message_user(  # type: ignore[attr-defined]
                    request,
                    f"Nothing recorded for {subject}: {' '.join(exc.messages)}",
                    messages.ERROR,
                )
                continue
            recorded += 1
        if recorded:
            self.message_user(  # type: ignore[attr-defined]
                request,
                f"Custody event recorded for {recorded} object(s).",
                messages.SUCCESS,
            )

    def _move_kind(self, subject: Model) -> str:
        """Return "stored" the first time, "moved" afterwards."""
        has_events = CustodyEvent.objects.filter(
            **{self.custody_subject: subject}
        ).exists()
        return CustodyEvent.MOVED if has_events else CustodyEvent.STORED
