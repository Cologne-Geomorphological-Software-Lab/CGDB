"""Django admin for geodata models (Landform).

tech debt LBG4: plain Django staff/model-level permissions are deliberate
here too - Landform regions are a shared, global catalog with no natural
per-object owner (see laboratory/admin.py and bibliography/admin.py's
ReferenceAdmin for the other two data points in this app-family decision).
"""

from __future__ import annotations

from django.contrib.gis import admin
from import_export.admin import ImportExportMixin
from unfold.admin import ModelAdmin
from unfold.contrib.filters.admin import AllValuesCheckboxFilter

from prototype.imports import ImportFeedbackMixin
from prototype.mixins import (
    AUDIT_READONLY_FIELDS,
    CreatedUpdatedModelAdminMixin,
    HideAuditFieldsOnAddMixin,
)

from .models import Landform
from .resources import LandformResource


class GeoDataModelAdmin(
    HideAuditFieldsOnAddMixin,
    CreatedUpdatedModelAdminMixin,
    ModelAdmin,
    admin.GISModelAdmin,
):
    """Base admin for geodata models: Unfold styling + GIS map widget + audit fields."""

    readonly_fields = AUDIT_READONLY_FIELDS


@admin.register(Landform)
class LandformAdmin(ImportFeedbackMixin, ImportExportMixin, GeoDataModelAdmin):
    """Admin for Murphy Landform region polygons."""

    resource_classes = [LandformResource]

    list_display = (
        "name_str",
        "murphy_code",
        "division",
        "continent",
        "created_at",
    )
    list_filter = [("continent", AllValuesCheckboxFilter)]
    list_filter_sheet = False
    list_filter_submit = True
    search_fields = (
        "name_str",
        "brid_nam",
        "murphy_code",
        "division",
        "province",
    )
    fieldsets = (
        (
            None,
            {
                "fields": ("geometry", "source"),
            },
        ),
        (
            "Classification",
            {
                "fields": (
                    "murphy_code",
                    "brid_nam",
                    "name_str",
                    "division",
                    "province",
                    "section",
                    "continent",
                ),
            },
        ),
        (
            "Codes",
            {
                "fields": (
                    "structure",
                    "moist_dry",
                    "topog",
                    "process",
                    "glaciate",
                ),
                "classes": ("collapse",),
            },
        ),
        (
            "Volcanism",
            {
                "fields": (
                    "volcanism",
                    "volc_name",
                    "si_vol_num",
                    "vol_reg",
                    "vol_prov",
                ),
                "classes": ("collapse",),
            },
        ),
        (
            "Tectonics",
            {
                "fields": (
                    "plate_1",
                    "plate_2",
                    "plate_3",
                    "plate_4",
                    "plate_5",
                ),
                "classes": ("collapse",),
            },
        ),
        (
            "Geometry metrics",
            {
                "fields": ("area_geo", "shape_length", "shape_area", "notes"),
                "classes": ("collapse",),
            },
        ),
        (
            "Audit",
            {
                "fields": (
                    "created_at",
                    "modified_at",
                    "created_by",
                    "updated_by",
                ),
                "classes": ("collapse",),
            },
        ),
    )
