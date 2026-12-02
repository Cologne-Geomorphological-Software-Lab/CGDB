"""Changelist filters that list only records the user can view."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from django.contrib.admin import RelatedFieldListFilter
from unfold.contrib.filters.admin import RelatedDropdownFilter

if TYPE_CHECKING:
    from django.contrib.admin import ModelAdmin
    from django.db.models import ForeignKey
    from django.http import HttpRequest

    _FilterBase = RelatedFieldListFilter
else:
    _FilterBase = object


class _VisibleChoicesFilterMixin(_FilterBase):
    """Limit the choices to the related model's own changelist.

    Django lists every related record, whatever the user may view. The
    related admin's get_queryset() already applies the project rules.
    """

    def field_choices(
        self,
        field: ForeignKey,
        request: HttpRequest,
        model_admin: ModelAdmin,
    ) -> list[tuple[str, str]]:
        """Return the choices for the records the user can view."""
        related_admin = model_admin.admin_site.get_model_admin(
            field.remote_field.model
        )
        visible = related_admin.get_queryset(request).values("pk")
        choices = field.get_choices(
            include_blank=False,
            ordering=self.field_admin_ordering(field, request, model_admin),
            limit_choices_to={"pk__in": visible},
        )
        return cast("list[tuple[str, str]]", choices)


class VisibleRelatedFilter(_VisibleChoicesFilterMixin, RelatedFieldListFilter):
    """Django's related filter, limited to records the user can view."""


class VisibleRelatedDropdownFilter(
    _VisibleChoicesFilterMixin, RelatedDropdownFilter
):
    """Unfold's dropdown filter, limited to records the user can view."""
