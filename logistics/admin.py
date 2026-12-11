"""Admin configuration for the logistics app.

Storage locations are a register of the institution, not project data, so
these admins use plain model-level permissions like the laboratory catalog
(laboratory/admin.py): every role may view, the "Laboratory" group edits.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.contrib import admin
from unfold.admin import ModelAdmin, TabularInline
from unfold.contrib.filters.admin import ChoicesDropdownFilter
from unfold.decorators import display

from prototype.mixins import AUDIT_READONLY_FIELDS

from .models import StorageLocation

if TYPE_CHECKING:
    from django.db.models import QuerySet
    from django.http import HttpRequest


class StorageLocationChildInline(TabularInline):
    """Places and containers directly inside a storage location."""

    model = StorageLocation
    fk_name = "parent"
    extra = 0
    fields = ["code", "label", "kind", "conditions", "active"]
    show_change_link = True
    verbose_name = "content"
    verbose_name_plural = "contents: places and containers"


class StorageLocationAdmin(ModelAdmin):
    """Admin for the register of storage places and containers."""

    change_form_show_cancel_button = True
    list_fullwidth = True
    list_display = ["code", "path", "kind", "conditions", "active"]
    list_filter = [("kind", ChoicesDropdownFilter), "active"]
    list_filter_sheet = False
    list_filter_submit = True
    search_fields = ["code", "label"]
    autocomplete_fields = ["parent"]
    readonly_fields = AUDIT_READONLY_FIELDS
    inlines = [StorageLocationChildInline]
    fieldsets = (
        (
            None,
            {
                "fields": (
                    ("code", "kind"),
                    "label",
                    "parent",
                    "conditions",
                    "active",
                    ("created_by", "created_at"),
                    ("updated_by", "modified_at"),
                ),
            },
        ),
    )

    def get_queryset(self, request: HttpRequest) -> QuerySet[StorageLocation]:
        """Fetch parents along, for the path column."""
        # ModelAdmin is unparameterised here, so mypy sees Any without the
        # annotation.
        queryset: QuerySet[StorageLocation] = (
            super()
            .get_queryset(request)
            .select_related("parent__parent__parent")
        )
        return queryset

    @display(description="Path")
    def path(self, obj: StorageLocation) -> str:
        """Return the full path of labels from the top-level place."""
        return str(obj)


admin.site.register(StorageLocation, StorageLocationAdmin)
