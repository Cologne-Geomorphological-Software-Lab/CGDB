"""Sample admin for the assignees of open orders (#363).

An assignee works on an order's samples without being a member of their
projects. On such a sample the change form shows the sample with its
project and location by name only, and only the preparation state can be
edited; custody events go through the changelist actions. From the
sample, the assignee adds subsamples: they take project, location, layer
and core section from the parent and join the parent's open orders.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from django import forms as django_forms
from django.contrib.gis import admin
from django.urls import reverse
from django.utils.html import format_html

from logistics.access import sample_project
from logistics.services import add_subsample_to_orders
from prototype.access import (
    addable_projects,
    has_project_perm,
    order_samples,
)

from .models import Sample

if TYPE_CHECKING:
    from collections.abc import Sequence

    from django.contrib.admin.options import _FieldsetSpec
    from django.db.models import ForeignKey, QuerySet
    from django.forms import ModelChoiceField, ModelForm

    from prototype.mixins import AuthenticatedHttpRequest
    from prototype.mixins import HybridProjectPermissionMixin as _Base
else:
    _Base = object


# What an assignee sees of a sample. Only preparation_state is editable.
ORDER_SAMPLE_FIELDS: tuple[Any, ...] = (
    ("identifier", "igsn"),
    ("project_name", "location_name"),
    ("type", "material"),
    ("depth_top", "depth_bottom", "depth_mid"),
    "preparation_state",
    ("current_storage", "custody_status"),
    "description",
    "subsample_link",
)

# What an assignee enters for a subsample. The rest comes from the parent.
SUBSAMPLE_FIELDS: tuple[Any, ...] = (
    "parent",
    ("identifier", "igsn"),
    ("type", "material"),
    ("depth_top", "depth_bottom"),
    ("date", "weight"),
    "preparation_state",
    "description",
)


def _flatten(fields: Sequence[Any]) -> list[str]:
    """Return the field names of a fieldset's fields option."""
    names: list[str] = []
    for entry in fields:
        names.extend(entry if isinstance(entry, tuple) else (entry,))
    return names


class SubsampleForm(django_forms.ModelForm):  # type: ignore[type-arg]
    """Add form for a subsample of an order's sample.

    Project, location, layer and core section are not on the form: they
    come from the parent, which an assignee could not choose otherwise.
    """

    def clean(self) -> dict[str, Any]:
        """Take the parent's place and refuse an identifier already in use."""
        cleaned: dict[str, Any] = super().clean() or {}
        parent: Sample | None = cleaned.get("parent")
        if parent is None:
            return cleaned
        sample = self.instance
        sample.project = parent.project
        sample.location = parent.location
        sample.layer = parent.layer
        sample.core_section = parent.core_section
        project = sample_project(parent)
        identifier = cleaned.get("identifier")
        if (
            identifier
            and project is not None
            and Sample.objects.filter(
                project=project, identifier=identifier
            ).exists()
        ):
            self.add_error(
                "identifier",
                f"Project {project} already has a sample {identifier}.",
            )
        return cleaned


class SampleOrderAccessMixin(_Base):
    """Admin behaviour of SampleAdmin for the assignees of open orders."""

    order_access = True

    def is_order_only(
        self, request: AuthenticatedHttpRequest, obj: Sample | None
    ) -> bool:
        """Return True if the user reaches *obj* through an order alone.

        That is, without change_project on the sample's project.
        """
        if obj is None or request.user.is_superuser:
            return False
        project = sample_project(obj)
        if project is not None and has_project_perm(
            request.user, "change", project
        ):
            return False
        return self.is_order_sample(request, obj, "view")

    def adds_subsample(self, request: AuthenticatedHttpRequest) -> bool:
        """Return True if the add form is the subsample form.

        It is for users who can add samples only through an order, and for
        others when ?parent= names an order's sample in a project they
        cannot add to.
        """
        match = request.resolver_match
        if (
            request.user.is_superuser
            or match is None
            or match.url_name != "field_data_sample_add"
        ):
            return False
        candidates = order_samples(request.user)
        if not candidates.exists():
            return False
        addable = addable_projects(request.user)
        if not addable.exists():
            return True
        parent_id = request.GET.get("parent", "")
        if not parent_id.isdigit():
            return False
        parent = candidates.filter(pk=parent_id).first()
        if parent is None:
            return False
        project = sample_project(parent)
        return project is None or not addable.filter(pk=project.pk).exists()

    def get_fieldsets(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self, request: AuthenticatedHttpRequest, obj: Sample | None = None
    ) -> _FieldsetSpec:
        """Show the reduced form to assignees, see the module docstring."""
        if self.is_order_only(request, obj):
            return cast(
                "_FieldsetSpec", (("Sample", {"fields": ORDER_SAMPLE_FIELDS}),)
            )
        if obj is None and self.adds_subsample(request):
            return cast(
                "_FieldsetSpec", (("Subsample", {"fields": SUBSAMPLE_FIELDS}),)
            )
        return super().get_fieldsets(request, obj)

    def get_readonly_fields(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self, request: AuthenticatedHttpRequest, obj: Sample | None = None
    ) -> Sequence[str]:
        """Make everything but the preparation state read-only for assignees."""
        if self.is_order_only(request, obj):
            return [
                name
                for name in _flatten(ORDER_SAMPLE_FIELDS)
                if name != "preparation_state"
            ]
        return super().get_readonly_fields(request, obj)

    def get_autocomplete_fields(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self, request: AuthenticatedHttpRequest
    ) -> Sequence[str]:
        """Offer the parents of a subsample as a plain list."""
        fields = super().get_autocomplete_fields(request)
        if self.adds_subsample(request):
            return [name for name in fields if name != "parent"]
        return fields

    def get_form(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self,
        request: AuthenticatedHttpRequest,
        obj: Sample | None = None,
        change: bool = False,  # noqa: FBT002  # Django's signature
        **kwargs: object,
    ) -> type[ModelForm]:  # type: ignore[type-arg]
        """Use SubsampleForm for the subsample form."""
        if obj is None and self.adds_subsample(request):
            kwargs["form"] = SubsampleForm
        return super().get_form(request, obj, change, **kwargs)

    def formfield_for_foreignkey(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self,
        db_field: ForeignKey[Any, Any],
        request: AuthenticatedHttpRequest,
        **kwargs: object,
    ) -> ModelChoiceField[Any] | None:
        """Offer the order's samples as parents on the subsample form."""
        if db_field.name == "parent" and self.adds_subsample(request):
            kwargs["queryset"] = order_samples(request.user)
            kwargs["required"] = True
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def save_model(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self,
        request: AuthenticatedHttpRequest,
        obj: Sample,
        form: ModelForm,  # type: ignore[type-arg]
        change: bool,
    ) -> None:
        """Put a new subsample into the parent's open orders."""
        super().save_model(request, obj, form, change)
        if not change and isinstance(form, SubsampleForm):
            add_subsample_to_orders(request.user, obj)

    def _changeable(
        self,
        request: AuthenticatedHttpRequest,
        queryset: QuerySet[Any],
        *,
        through_orders: bool = False,
    ) -> QuerySet[Any]:
        """Narrow *queryset* to the samples the user may change.

        Tags and moves need change_project. With *through_orders*, the
        samples of the user's open orders count too.
        """
        if request.user.is_superuser:
            return queryset
        return queryset.filter(
            pk__in=[
                obj.pk
                for obj in queryset
                if self.has_change_permission(request, obj)
                and (through_orders or not self.is_order_only(request, obj))
            ]
        )

    @admin.display(description="Project")
    def project_name(self, obj: Sample) -> str:
        """Return the sample's project by name, without a link."""
        project = sample_project(obj)
        return str(project) if project is not None else "-"

    @admin.display(description="Location")
    def location_name(self, obj: Sample) -> str:
        """Return the sample's location by name, without a link."""
        return str(obj.location) if obj.location is not None else "-"

    @admin.display(description="Subsamples")
    def subsample_link(self, obj: Sample) -> str:
        """Link to the subsample form for this sample."""
        url = reverse("admin:field_data_sample_add")
        return format_html(
            '<a href="{}?parent={}">Add subsample</a>', url, obj.pk
        )
