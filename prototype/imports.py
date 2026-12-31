"""Table imports that people can use with the files they have (#246).

django-import-export reads a file and reports problems in terms of its own
machinery: ``'InvalidDimensions' encountered while trying to read file``,
``Field 'id' expected a number``, ``get() returned more than one Sample``.
This module puts a layer in front of it:

- ``ExcelCSV`` reads the CSV files a German Excel writes: semicolons, a
  Windows-1252 encoding and decimal commas.
- ``LookupWidget`` and its subclasses resolve a reference column to a record
  and say in words what went wrong: no match, or several.
- ``ChoiceWidget`` checks a column with fixed choices and names the allowed
  values.
- ``ColumnCheckResourceMixin`` refuses a file whose columns don't fit before
  any row is looked at.
- ``ImportFeedbackMixin`` gives the admin's import page plain read errors and
  a downloadable template with the allowed values.
"""

from __future__ import annotations

import csv
import io
import re
from typing import TYPE_CHECKING, Any, ClassVar, cast

import tablib
from django.core.exceptions import FieldDoesNotExist, PermissionDenied
from django.http import HttpResponse
from django.urls import path, reverse
from django.utils.html import format_html
from import_export.formats import base_formats
from import_export.widgets import CharWidget, ForeignKeyWidget
from openpyxl import Workbook
from openpyxl.styles import Font

from .access import accessible_projects, accessible_samples, is_superuser

if TYPE_CHECKING:
    from django.db.models import Model, QuerySet
    from django.http import HttpRequest
    from django.urls import URLPattern
    from import_export.fields import Field

    from field_data.models import Sample

    _ResourceBase = Any
    _AdminBase = Any
else:
    _ResourceBase = object
    _AdminBase = object


# ── Reading CSV files ────────────────────────────────────────────────────────


class ImportFileError(ValueError):
    """The file could not be read; the message says why in plain words."""


# Excel "CSV UTF-8" starts with a byte order mark (utf-8-sig drops it);
# Excel's plain "CSV" on a German Windows writes Windows-1252.
_ENCODINGS = ("utf-8-sig", "cp1252")
_DELIMITERS = ";,\t"
# "1,5" or "-0,25": a decimal comma, as a German Excel writes numbers.
_DECIMAL_COMMA = re.compile(r"^[+-]?\d+,\d+$")


def _decode(data: bytes) -> str:
    for encoding in _ENCODINGS:
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    # cp1252 leaves five byte values undefined; nothing else to try.
    msg = (
        "The file's text encoding is not supported. In Excel, save it as"
        ' "CSV UTF-8 (comma delimited)".'
    )
    raise ImportFileError(msg)


def _delimiter(text: str) -> str:
    """The delimiter of the header line: semicolon, comma or tab."""
    header = text.lstrip().splitlines()[0] if text.strip() else ""
    try:
        return csv.Sniffer().sniff(header, delimiters=_DELIMITERS).delimiter
    except csv.Error:
        # A single column has no delimiter to find.
        return ","


class ExcelCSV(base_formats.CSV):
    """CSV as Excel writes it, comma or semicolon, UTF-8 or Windows-1252.

    The admin reads the file as bytes (is_binary), so the encoding is
    decided here, not by django-import-export's fixed utf-8-sig. A file
    separated by semicolons comes from a locale with decimal commas: there,
    a cell that is only a number with a comma, "1,5", becomes "1.5". Other
    cells, and comma-separated files, are left as they are.
    """

    def is_binary(self) -> bool:
        """Read raw bytes, so the encoding can be detected."""
        return True

    def get_read_mode(self) -> str:
        """Open uploads in binary mode, to match is_binary()."""
        return "rb"

    def create_dataset(
        self,
        in_stream: bytes | str,
        **kwargs: Any,  # noqa: ANN401  # tablib's keywords
    ) -> tablib.Dataset:
        """Decode, find the delimiter and read the rows."""
        text = (
            _decode(in_stream) if isinstance(in_stream, bytes) else in_stream
        )
        if not text.strip():
            msg = "The file is empty."
            raise ImportFileError(msg)
        delimiter = _delimiter(text)
        try:
            dataset = tablib.import_set(
                text, format="csv", delimiter=delimiter, **kwargs
            )
        except tablib.InvalidDimensions as exc:
            msg = (
                "Some rows have more or fewer cells than the header row. Check"
                " for line breaks inside cells and for cells that contain the"
                f" delimiter ({'semicolon' if delimiter == ';' else 'comma'})."
            )
            raise ImportFileError(msg) from exc
        if delimiter == ";":
            _convert_decimal_commas(dataset)
        return dataset


def _convert_decimal_commas(dataset: tablib.Dataset) -> None:
    rows = [
        tuple(
            cell.replace(",", ".")
            if isinstance(cell, str) and _DECIMAL_COMMA.match(cell.strip())
            else cell
            for cell in row
        )
        for row in dataset
    ]
    headers = dataset.headers
    dataset.wipe()
    dataset.headers = headers
    for row in rows:
        dataset.append(row)


# The formats offered on the import page. Export keeps the library's list.
IMPORT_FORMATS = [
    ExcelCSV,
    base_formats.XLSX,
    base_formats.TSV,
    base_formats.JSON,
    base_formats.YAML,
]


# ── Reference columns ────────────────────────────────────────────────────────


class LookupWidget(ForeignKeyWidget):
    """A ForeignKeyWidget whose errors name the column value and the model.

    With project_lookup, only records of projects the user may view are
    candidates (e.g. "project" for campaigns), so a label used in two
    projects resolves to the user's own, and no message names a record the
    user may not see. Subclasses narrow further with scope(); the import's
    user arrives in the keywords of every clean() call.
    """

    def __init__(
        self,
        model: type[Model],
        field: str = "pk",
        *,
        project_lookup: str | None = None,
        **kwargs: Any,  # noqa: ANN401  # ForeignKeyWidget's keywords
    ) -> None:
        """Remember how to reach the project, if the model has one."""
        super().__init__(model, field=field, **kwargs)
        self.project_lookup = project_lookup

    def scope(
        self,
        queryset: QuerySet[Model],
        row: dict[str, Any],  # noqa: ARG002  # used by subclasses
        user: object,
    ) -> QuerySet[Model]:
        """The records this row may refer to."""
        if self.project_lookup is None or user is None or is_superuser(user):
            return queryset
        project_ids = accessible_projects(user).values("pk")
        return queryset.filter(**{f"{self.project_lookup}__in": project_ids})

    def describe(self, value: object) -> str:
        """The value as the error messages quote it."""
        noun = self.model._meta.verbose_name
        return f"{noun} with {self.field.replace('_', ' ')} “{value}”"

    def clean(
        self,
        value: object,
        row: dict[str, Any] | None = None,
        **kwargs: Any,  # noqa: ANN401  # import-export's keywords
    ) -> Model | None:
        """Return the one matching record, or raise ValueError saying why."""
        if value in (None, ""):
            return None
        value = str(value).strip()
        row = row or {}
        candidates = self.scope(
            self.model._default_manager.all(), row, kwargs.get("user")
        )
        matches = list(candidates.filter(**{self.field: value})[:2])
        if not matches:
            msg = f"There is no {self.describe(value)}."
            raise ValueError(msg)
        if len(matches) > 1:
            raise ValueError(self.ambiguous(value, candidates))
        return matches[0]

    def ambiguous(
        self,
        value: str,
        candidates: QuerySet[Model],  # noqa: ARG002  # used by subclasses
    ) -> str:
        """Message for a value that matches more than one record."""
        return f"There is more than one {self.describe(value)}."


class ProjectLabelWidget(LookupWidget):
    """A project by its label, among the projects the user may view.

    Labels are not unique across all projects, but they are what people
    know a project by. Limiting the lookup to the user's projects also keeps
    an error message from naming a project the user may not see.
    """

    def __init__(self, **kwargs: Any) -> None:  # noqa: ANN401  # ForeignKeyWidget's keywords
        """Look projects up by label."""
        from prototype.models import Project

        super().__init__(Project, field="label", project_lookup="pk", **kwargs)


class SampleWidget(LookupWidget):
    """A sample by identifier, narrowed by an optional "project" column.

    A sample identifier is unique per project only (#75). If the row names
    a project label, only that project's samples count. Without one, an
    identifier found in two of the user's projects is reported with both
    labels, so the user knows what to add.
    """

    PROJECT_COLUMN = "project"

    def __init__(self, **kwargs: Any) -> None:  # noqa: ANN401  # ForeignKeyWidget's keywords
        """Look samples up by identifier."""
        from field_data.models import Sample

        super().__init__(Sample, field="identifier", **kwargs)

    def scope(
        self, queryset: QuerySet[Model], row: dict[str, Any], user: object
    ) -> QuerySet[Model]:
        """Samples the user may view, of the row's project if it names one."""
        if user is not None:
            queryset = queryset.filter(
                pk__in=accessible_samples(user).values("pk")
            )
        label = str(row.get(self.PROJECT_COLUMN) or "").strip()
        if label:
            queryset = queryset.filter(project__label=label)
        return queryset

    def describe(self, value: object) -> str:
        """Name the sample by its identifier only."""
        return f"sample “{value}”"

    def clean(
        self,
        value: object,
        row: dict[str, Any] | None = None,
        **kwargs: Any,  # noqa: ANN401  # import-export's keywords
    ) -> Model | None:
        """As LookupWidget, naming the project when the row gives one."""
        try:
            return super().clean(value, row, **kwargs)
        except ValueError as exc:
            label = str((row or {}).get(self.PROJECT_COLUMN) or "").strip()
            if label and str(exc).startswith("There is no"):
                msg = f"There is no sample “{str(value).strip()}” in project {label}."
                raise ValueError(msg) from exc
            raise

    def ambiguous(self, value: str, candidates: QuerySet[Model]) -> str:
        """Name the projects that have this identifier."""
        sample_qs = cast("QuerySet[Sample]", candidates)
        labels = sorted(
            {
                label or "(no project)"
                for label in sample_qs.filter(identifier=value).values_list(
                    "project__label", flat=True
                )
            }
        )
        return (
            f"Sample “{value}” exists in {' and '.join(labels)}."
            " Add a project column with the project label."
        )


# ── Choice columns ───────────────────────────────────────────────────────────


class ChoiceWidget(CharWidget):
    """A column with the fixed choices of a model field, given by value.

    An empty cell becomes None. With saves_null_values=False on the resource
    field, the record then keeps its value and a new one gets the model's
    default; import-export's own field would reset both to the default.
    """

    def __init__(self, model: type[Model], field: str) -> None:
        """Take the allowed values from the model field."""
        super().__init__()
        self.allowed = _choice_values(model._meta.get_field(field))

    def clean(
        self,
        value: object,
        row: dict[str, Any] | None = None,
        **kwargs: Any,  # noqa: ANN401  # import-export's keywords
    ) -> str | None:
        """Return the value, or raise ValueError listing the allowed ones."""
        text = super().clean(value, row, **kwargs).strip()
        if not text:
            return None
        if text not in self.allowed:
            msg = (
                f"“{text}” is not an allowed value. Allowed values:"
                f" {', '.join(self.allowed)}."
            )
            raise ValueError(msg)
        return text


def _choice_values(model_field: Any) -> list[str]:  # noqa: ANN401  # Django field types vary
    """The values of a field's choices, without the names of groups."""
    return [str(value) for value, _label in model_field.flatchoices]


# ── Columns ──────────────────────────────────────────────────────────────────


def _model_field(resource: Any, field: Field) -> Any:  # noqa: ANN401  # Django field types vary
    """The model field a resource field writes to, if it is a direct one."""
    if not field.attribute or "__" in field.attribute:
        return None
    try:
        return resource._meta.model._meta.get_field(field.attribute)
    except FieldDoesNotExist:
        return None


def is_required(resource: Any, field: Field) -> bool:  # noqa: ANN401  # import-export resource
    """Whether a new record cannot be saved without this column."""
    if field.readonly:
        return False
    model_field = _model_field(resource, field)
    if (
        model_field is None
        or model_field.primary_key
        or model_field.auto_created
    ):
        return False
    return not (
        model_field.blank or model_field.null or model_field.has_default()
    )


class ColumnCheckResourceMixin(_ResourceBase):
    """Refuse a file whose columns don't fit, before any row is imported.

    Unknown columns are refused, because a misspelt header ("indentifier")
    would otherwise be ignored without a word. Required columns are only
    demanded when the file creates records: if every row has an id, it
    updates existing ones and may leave columns out.
    """

    #: Columns a resource reads although no field is declared for them.
    extra_columns: ClassVar[tuple[str, ...]] = ()

    def optional_columns(self) -> set[str]:
        """Required columns that are not needed in this import."""
        return set()

    def known_columns(self) -> set[str]:
        """Every column this import understands."""
        return {f.column_name for f in self.get_import_fields()} | set(
            self.extra_columns
        )

    def required_columns(self) -> list[str]:
        """Columns a new record needs, in import order."""
        optional = self.optional_columns()
        return [
            f.column_name
            for f in self.get_import_fields()
            if is_required(self, f) and f.column_name not in optional
        ]

    def missing_columns(
        self, dataset: tablib.Dataset, headers: list[str]
    ) -> list[str]:
        """Required columns the file lacks, if it creates any record."""
        if not _creates_records(dataset, headers):
            return []
        return [c for c in self.required_columns() if c not in headers]

    def column_problems(self, dataset: tablib.Dataset) -> list[str]:
        """What is wrong with the file's header row, one sentence each."""
        headers = [str(h).strip() for h in (dataset.headers or [])]
        known = self.known_columns()
        missing = self.missing_columns(dataset, headers)
        unknown = [h for h in headers if h and h not in known]
        problems = []
        if missing:
            problems.append(f"Missing columns: {', '.join(missing)}.")
        if unknown:
            problems.append(
                f"Unknown columns: {', '.join(unknown)}. Allowed columns:"
                f" {', '.join(sorted(known))}."
            )
        return problems

    def before_import(self, dataset: tablib.Dataset, **kwargs: Any) -> None:  # noqa: ANN401  # import-export's keywords
        """Check the header row; on a mismatch, drop the rows and say why."""
        super().before_import(dataset, **kwargs)
        problems = self.column_problems(dataset)
        if not problems:
            return
        # Without rows, the page shows only this message, not one error per row.
        del dataset[0 : len(dataset)]
        raise ImportFileError(" ".join(problems))


def _creates_records(dataset: tablib.Dataset, headers: list[str]) -> bool:
    """Whether any row is new: no id column, or a row without an id."""
    if "id" not in headers:
        return True
    return any(str(value or "").strip() == "" for value in dataset["id"])


# ── Admin ────────────────────────────────────────────────────────────────────


def _allowed_values(resource: Any, field: Field, user: object) -> str:  # noqa: ANN401  # import-export resource
    """What a column accepts, as one line for the template."""
    widget = field.widget
    if isinstance(widget, SampleWidget):
        return (
            "Identifier of a sample in your projects. If an identifier exists"
            " in more than one project, add a project column."
        )
    if isinstance(widget, ForeignKeyWidget):
        queryset = widget.model._default_manager.all()
        if isinstance(widget, LookupWidget):
            queryset = widget.scope(queryset, {}, user)
        values = [
            str(v)
            for v in queryset.order_by(widget.field)
            .values_list(widget.field, flat=True)
            .distinct()[:200]
            if v not in (None, "")
        ]
        return ", ".join(values) if values else "(none available)"
    model_field = _model_field(resource, field)
    if model_field is None:
        return ""
    if model_field.choices:
        return ", ".join(_choice_values(model_field))
    return model_field.get_internal_type().removesuffix("Field").lower()


# What the template says about columns that no model field describes.
_EXTRA_COLUMN_HELP = {
    "project": (
        "Optional. Project label, to tell apart samples with the same"
        " identifier in different projects."
    ),
}


def _template_columns(resource: Any) -> list[tuple[str, Field | None]]:  # noqa: ANN401  # import-export resource
    """The template's columns in export order, extra columns included."""
    extra = list(getattr(resource, "extra_columns", ()))
    columns: list[tuple[str, Field | None]] = [
        (f.column_name, None if f.column_name in extra else f)
        for f in resource.get_import_fields()
        if f.column_name != "id" and (not f.readonly or f.column_name in extra)
    ]
    placed = {name for name, _field in columns}
    return columns + [(name, None) for name in extra if name not in placed]


def _describe_column(
    resource: Any,  # noqa: ANN401  # import-export resource
    name: str,
    field: Field | None,
    user: object,
) -> list[str]:
    """One row of the "allowed values" sheet."""
    if field is None:
        return [name, "no", _EXTRA_COLUMN_HELP.get(name, ""), ""]
    model_field = _model_field(resource, field)
    return [
        name,
        "yes" if is_required(resource, field) else "no",
        str(getattr(model_field, "help_text", "") or ""),
        _allowed_values(resource, field, user),
    ]


def _bold_sheet(workbook: Workbook, title: str, header: list[str]) -> Any:  # noqa: ANN401  # openpyxl worksheet
    sheet = workbook.create_sheet(title)
    sheet.append(header)
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    return sheet


def build_template(resource: Any, user: object) -> bytes:  # noqa: ANN401  # import-export resource
    """An XLSX with the import columns, and a sheet of what each accepts.

    The columns follow the export, so a filled-in template and an exported
    file look alike. Extra columns such as "project" are export-only fields
    on the resource and keep their place; any others go last.
    """
    columns = _template_columns(resource)
    workbook = Workbook()
    for sheet in list(workbook.worksheets):
        workbook.remove(sheet)
    _bold_sheet(workbook, "data", [name for name, _field in columns])
    info = _bold_sheet(
        workbook,
        "allowed values",
        ["column", "required", "description", "allowed values"],
    )
    for name, field in columns:
        info.append(_describe_column(resource, name, field, user))
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


class ImportFeedbackMixin(_AdminBase):
    """Admin mixin for table imports: plain read errors and a template.

    Put it before ImportExportMixin (or ImportMixin) in the bases.
    """

    # Overrides BaseImportMixin's property: ExcelCSV in place of plain CSV.
    import_formats = IMPORT_FORMATS

    def add_data_read_fail_error_to_form(
        self,
        form: Any,  # noqa: ANN401  # import-export's form
        e: Exception,
    ) -> None:
        """Show why the file could not be read, in words."""
        if isinstance(e, ImportFileError):
            form.add_error("import_file", str(e))
            return
        form.add_error(
            "import_file",
            "The file could not be read in the chosen format. Check that the"
            " format matches the file, for example xlsx for an Excel workbook.",
        )

    def _template_url_name(self) -> str:
        opts = self.model._meta
        return f"{opts.app_label}_{opts.model_name}_import_template"

    def get_urls(self) -> list[URLPattern]:
        """Add the template download next to the import view."""
        urls = [
            path(
                "import/template/",
                self.admin_site.admin_view(self.import_template_view),
                name=self._template_url_name(),
            )
        ]
        return urls + super().get_urls()

    def import_template_view(self, request: HttpRequest) -> HttpResponse:
        """Download the import template, with values the user may use."""
        if not self.has_import_permission(request):
            raise PermissionDenied
        resource_class = self.get_import_resource_classes(request)[0]
        resource = resource_class(**self.get_import_resource_kwargs(request))
        content = build_template(resource, request.user)
        response = HttpResponse(
            content,
            content_type=(
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            ),
        )
        filename = f"{self.model._meta.model_name}-import-template.xlsx"
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response

    def create_import_form(self, request: HttpRequest) -> Any:  # noqa: ANN401  # import-export's form
        """Point to the template next to the file field."""
        form = super().create_import_form(request)
        field = form.fields.get("import_file")
        if field is not None:
            url = reverse(f"admin:{self._template_url_name()}")
            field.help_text = format_html(
                "CSV with commas or semicolons, UTF-8 or Windows encoding, or"
                ' an Excel workbook. <a href="{}" class="underline">Download a'
                " template</a> with the columns and their allowed values.",
                url,
            )
        return form
