"""Export of a service order's samples and measurements for the client (#364).

Clients get their data as a file, not as an account. The tables use the
admin's export resources, so the columns are the ones the sample list and
the measurement lists export: one table for the samples and one per kind
of measurement that has rows. Either a ZIP of CSV files or, with openpyxl
installed, one workbook with a sheet per table.
"""

from __future__ import annotations

import importlib.util
import io
import zipfile
from typing import TYPE_CHECKING, Any, cast

import tablib
from django.apps import apps
from django.contrib import admin
from django.utils.text import get_valid_filename

from field_data.analyses import ANALYSIS_TYPES
from field_data.models import Sample

if TYPE_CHECKING:
    from django.db.models import Model, QuerySet
    from django.http import HttpRequest

    from .models import Order

CSV = "csv"
XLSX = "xlsx"
_CONTENT_TYPES = {
    CSV: "application/zip",
    XLSX: (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    ),
}
# Excel limits sheet names to 31 characters.
_SHEET_NAME_LENGTH = 31


def xlsx_available() -> bool:
    """Return True if openpyxl, which tablib needs for xlsx, is installed."""
    return importlib.util.find_spec("openpyxl") is not None


def order_tables(
    order: Order, request: HttpRequest
) -> list[tuple[str, tablib.Dataset]]:
    """Return (name, table) for the samples and each measurement kind."""
    sample_ids = order.items.values_list("sample_id", flat=True)  # pyright: ignore[reportAttributeAccessIssue]  # reverse FK related_name accessor
    tables = [
        (
            "samples",
            _export(Sample, Sample.objects.filter(pk__in=sample_ids), request),
        )
    ]
    for analysis in ANALYSIS_TYPES:
        model = apps.get_model(analysis.model)
        rows = model._default_manager.filter(sample_id__in=sample_ids)
        if rows.exists():
            tables.append((analysis.key, _export(model, rows, request)))
    return tables


def _export(
    model: type[Model], queryset: QuerySet[Any], request: HttpRequest
) -> tablib.Dataset:
    """Export *queryset* with the first export resource of *model*'s admin."""
    model_admin = cast("Any", admin.site._registry[model])
    resource_class = model_admin.get_export_resource_classes(request)[0]
    return cast("tablib.Dataset", resource_class().export(queryset))


def order_export(
    order: Order, request: HttpRequest, fmt: str
) -> tuple[bytes, str, str]:
    """Return the file content, its name and its content type."""
    tables = order_tables(order, request)
    name = get_valid_filename(order.reference)
    if fmt == XLSX:
        book = tablib.Databook()
        for title, table in tables:
            table.title = title[:_SHEET_NAME_LENGTH]
            book.add_sheet(table)
        content = cast("bytes", book.export("xlsx"))
        return content, f"{name}.xlsx", _CONTENT_TYPES[XLSX]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for title, table in tables:
            archive.writestr(f"{title}.csv", table.export("csv"))
    return buffer.getvalue(), f"{name}.zip", _CONTENT_TYPES[CSV]
