"""Django admin registrations for the analysis app."""

from __future__ import annotations

import base64
import io
import logging
from typing import TYPE_CHECKING, Any, cast

import matplotlib as mpl
import matplotlib.pyplot as plt
from django import forms
from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.forms.models import BaseInlineFormSet
from django.http import HttpResponseRedirect
from django.shortcuts import redirect
from django.urls import NoReverseMatch, reverse
from django.utils.safestring import mark_safe
from django.utils.translation import gettext_lazy as _
from import_export import resources
from import_export.admin import ExportMixin, ImportExportMixin
from PIL import Image
from unfold.admin import ModelAdmin, TabularInline
from unfold.contrib.filters.admin import (
    ChoicesDropdownFilter,
    RelatedDropdownFilter,
)
from unfold.decorators import display

from logistics.lab_results import OrderMatchImportMixin
from prototype.access import (
    accessible_samples,
    addable_projects,
    all_order_samples,
    has_project_perm,
    is_superuser,
)
from prototype.filters import VisibleRelatedDropdownFilter
from prototype.imports import ImportFeedbackMixin
from prototype.mixins import (
    CreatedUpdatedModelAdminMixin,
    NestedProjectPermissionMixin,
    ProjectInlinePermissionMixin,
)

from .access import order_raw_measurements
from .models import (
    GRAIN_SIZE_INPUT_FIELDS,
    GRAIN_SIZE_STATS_FIELDS,
    Algorithm,
    CosmogenicNuclideDating,
    Counting,
    GenericMeasurement,
    GrainSize,
    LuminescenceDating,
    MeasurementSeries,
    MicroXRFElementMap,
    MicroXRFMeasurement,
    Parameter,
    Pollen,
    PollenCount,
    RadiocarbonDating,
    RawMeasurement,
    RawProcessing,
    samples_outside_project,
)
from .mps_parser import mean_concentration, parse_mps_lines
from .resources import (
    GrainSizeResource,
    LuminescenceDatingResource,
    RadiocarbonDatingResource,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from django.db.models import ForeignKey, ManyToManyField, Model, QuerySet
    from django.forms import ModelChoiceField, ModelMultipleChoiceField
    from django.http import HttpResponse

    from field_data.models import Sample
    from prototype.mixins import AuthenticatedHttpRequest
    from prototype.models import Project

mpl.use("Agg")

logger = logging.getLogger(__name__)


def _normalize_float_image(img: Image.Image) -> Image.Image:
    """Convert a 32-bit float raster to 8-bit greyscale for display."""
    import numpy as np

    arr = np.array(img)
    arr = arr - arr.min()
    if arr.max() > 0:
        arr = arr / arr.max()
    return Image.fromarray((arr * 255).astype("uint8"), mode="L")


def _format_with_error(
    value: float | None, error: float | None, decimals: int = 2
) -> str:
    """Return 'value ± error' rounded to *decimals*, or an em-dash when *value* is absent."""
    if not value:
        return "—"
    if error is None:
        return f"{round(value, decimals)}"
    return f"{round(value, decimals)} ± {round(error, decimals)}"


if TYPE_CHECKING:
    # SampleContextMixin is only ever combined with ModelAdmin subclasses;
    # this lets the type checker see the ModelAdmin attributes and methods
    # it relies on, without actually changing its runtime base (which stays
    # plain `object`, so the concrete admin classes' own MRO/base-class
    # order is unaffected).
    _SampleContextBase = ModelAdmin
else:
    _SampleContextBase = object


class SampleContextMixin(_SampleContextBase):
    """Keeps all measurement forms under the Sample URL hierarchy.

    - add_view / change_view: redirect to the sample-scoped URL when accessed
      via the standard /admin/analysis/... paths.
    - get_changeform_initial_data: pre-fills the sample FK.
    - response_add / response_change: after saving, return to the Sample form.
    - get_list_display / get_list_filter / get_search_fields: the list of
      all rows names each row's sample and filters by project and sample;
      a sample's tab lists only its few rows, without filters or search
      (#219).
    """

    list_filter_sheet = False
    list_filter_submit = True

    def _is_sample_scoped(self, request: AuthenticatedHttpRequest) -> bool:
        url_name = (
            getattr(getattr(request, "resolver_match", None), "url_name", "")
            or ""
        )
        return url_name.startswith("field_data_sample_")

    def get_list_display(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self, request: AuthenticatedHttpRequest
    ) -> Sequence[Any]:
        """The type's columns, after the sample outside a sample's tab."""
        columns = list(super().get_list_display(request))
        if self._is_sample_scoped(request):
            return columns
        return ["sample", *columns]

    def get_list_filter(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self, request: AuthenticatedHttpRequest
    ) -> Sequence[Any]:
        """By project, then the type's own filters; none on a sample's tab."""
        if self._is_sample_scoped(request):
            return []
        return [
            ("sample__project", VisibleRelatedDropdownFilter),
            *super().get_list_filter(request),
        ]

    def get_search_fields(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self, request: AuthenticatedHttpRequest
    ) -> Sequence[str]:
        """The sample's identifier, then the type's own fields; none on a tab."""
        if self._is_sample_scoped(request):
            return []
        return ["sample__identifier", *super().get_search_fields(request)]

    def _sample_pk_from_add_request(
        self, request: AuthenticatedHttpRequest
    ) -> str | None:
        from field_data.utils import extract_sample_pk_from_get

        return extract_sample_pk_from_get(request.GET)

    def changelist_view(
        self,
        request: AuthenticatedHttpRequest,
        extra_context: dict | None = None,
    ) -> HttpResponse:
        """Redirect to the sample-scoped changelist when a sample filter is active."""
        if not self._is_sample_scoped(request):
            sample_pk = request.GET.get("sample__id__exact", "")
            if sample_pk and sample_pk.isdigit():
                model_name = self.model._meta.model_name
                try:
                    url = reverse(
                        f"admin:field_data_sample_{model_name}",
                        args=[sample_pk],
                    )
                    return redirect(url)
                except NoReverseMatch:
                    pass
        return super().changelist_view(request, extra_context)

    def add_view(
        self,
        request: AuthenticatedHttpRequest,
        form_url: str = "",
        extra_context: dict | None = None,
    ) -> HttpResponse:
        """Redirect to the sample-scoped add URL when accessed outside sample context."""
        if request.method == "GET" and not self._is_sample_scoped(request):
            sample_pk = self._sample_pk_from_add_request(request)
            if sample_pk:
                model_name = self.model._meta.model_name
                try:
                    url = reverse(
                        f"admin:field_data_sample_{model_name}_add",
                        args=[sample_pk],
                    )
                    return redirect(url)
                except NoReverseMatch:
                    pass
        return super().add_view(request, form_url, extra_context)

    def change_view(
        self,
        request: AuthenticatedHttpRequest,
        object_id: str,
        form_url: str = "",
        extra_context: dict | None = None,
    ) -> HttpResponse:
        """Redirect to the sample-scoped change URL when accessed outside sample context."""
        if request.method == "GET" and not self._is_sample_scoped(request):
            obj = self.get_object(request, object_id)
            if obj and obj.sample_id:
                model_name = self.model._meta.model_name
                try:
                    url = reverse(
                        f"admin:field_data_sample_{model_name}_change",
                        args=[obj.sample_id, object_id],
                    )
                    return redirect(url)
                except NoReverseMatch:
                    pass
        return super().change_view(request, object_id, form_url, extra_context)

    def get_changeform_initial_data(
        self, request: AuthenticatedHttpRequest
    ) -> dict:
        """Pre-fill the sample FK from changelist filter parameters."""
        initial = super().get_changeform_initial_data(request)
        if "sample" not in initial:
            from urllib.parse import parse_qs

            cl_filters = request.GET.get("_changelist_filters", "")
            if cl_filters:
                params = parse_qs(cl_filters)
                pk_list = params.get("sample__id__exact", [])
                if pk_list:
                    initial["sample"] = pk_list[0]
        return initial

    def _redirect_to_sample(self, obj: object) -> HttpResponseRedirect | None:
        """Redirect to the sample's tab for this analysis, if obj has a sample.

        Falls back to the sample's change form for models without a
        registered sub-view (SampleAdmin._ANALYSIS_REGISTRY).
        """
        sample_id = getattr(obj, "sample_id", None)
        if not sample_id:
            return None
        model_name = self.model._meta.model_name
        try:
            url = reverse(
                f"admin:field_data_sample_{model_name}", args=[sample_id]
            )
        except NoReverseMatch:
            url = reverse("admin:field_data_sample_change", args=[sample_id])
        return HttpResponseRedirect(url)

    # Django calls these two hooks only for a plain "Save", after it has
    # added the success message. Overriding response_add/response_change
    # instead, as this mixin used to, returned before the message existed,
    # so the user saw the sample form with no sign that anything had been
    # saved (#242).

    def response_post_save_add(
        self,
        request: AuthenticatedHttpRequest,
        obj: object,
    ) -> HttpResponseRedirect:
        """Return to the parent sample's analysis tab after a successful add."""
        return self._redirect_to_sample(obj) or super().response_post_save_add(
            request, obj
        )

    def response_post_save_change(
        self,
        request: AuthenticatedHttpRequest,
        obj: object,
    ) -> HttpResponseRedirect:
        """Return to the parent sample's analysis tab after a successful change."""
        return self._redirect_to_sample(
            obj
        ) or super().response_post_save_change(request, obj)


# ======================
# RAW DATA ADMIN
# ======================


_ALGORITHM_FILE_EXTENSIONS = {
    "Python": (".py",),
    "R": (".r",),
    "MATLAB": (".m",),
    "Julia": (".jl",),
}
_ALGORITHM_MAX_FILE_SIZE_MB = 10


class AlgorithmForm(forms.ModelForm):
    """ModelForm for Algorithm enforcing a size cap and an extension allowlist.

    tech debt A21: Algorithm.file accepts an arbitrary uploaded
    script/executable and previously had no size or extension validation at
    all — a weaker guard than GrainSizeImportForm.clean_file's, despite this
    being the more sensitive upload. "Other" has no single matching
    extension, so only the size cap applies to it.
    """

    class Meta:
        """Form metadata for AlgorithmForm."""

        model = Algorithm
        fields = [
            "name",
            "version",
            "description",
            "link",
            "file",
            "programming_language",
        ]

    def clean(self) -> dict[str, object]:
        """Validate the uploaded file's size and, when known, its extension."""
        cleaned_data = super().clean() or {}
        file = cleaned_data.get("file")
        if not file:
            return cleaned_data

        max_size_bytes = _ALGORITHM_MAX_FILE_SIZE_MB * 1024 * 1024
        if file.size > max_size_bytes:
            raise ValidationError(
                _(
                    "File size (%(size).1fMB) exceeds maximum allowed size of %(max)sMB.",
                )
                % {
                    "size": file.size / (1024 * 1024),
                    "max": _ALGORITHM_MAX_FILE_SIZE_MB,
                },
            )

        language = cast("str | None", cleaned_data.get("programming_language"))
        allowed_extensions = _ALGORITHM_FILE_EXTENSIONS.get(language or "")
        if allowed_extensions and not file.name.lower().endswith(
            allowed_extensions,
        ):
            raise ValidationError(
                _(
                    "File extension does not match the selected programming "
                    "language (%(language)s). Expected one of: %(extensions)s.",
                )
                % {
                    "language": language,
                    "extensions": ", ".join(allowed_extensions),
                },
            )
        return cleaned_data


class AlgorithmAdmin(ExportMixin, ModelAdmin):
    """Admin for the Algorithm model."""

    form = AlgorithmForm
    change_form_show_cancel_button = True
    list_fullwidth = True
    list_display = ["name", "version", "programming_language"]
    search_fields = ["name", "version"]
    ordering = ["name", "version"]


class RawMeasurementAdminForm(forms.ModelForm):
    """ModelForm for RawMeasurement: every sample must belong to its project.

    Sample.clean() enforces the same rule between a sample and its location;
    this relation is a ManyToManyField, which Model.clean() cannot see, so
    the check lives on the form and on the serializer (#244).

    Left empty, the project is taken from the samples, which must then
    share one. Without add_project on that project, every sample must come
    from an open order of the user (#363). RawMeasurementAdmin.get_form()
    sets *user*.
    """

    user: object = None

    class Meta:
        """Form metadata."""

        model = RawMeasurement
        fields = "__all__"  # noqa: DJ007 — admin form; fieldsets control visibility

    def clean(self) -> dict | None:
        """Reject samples of other projects, naming them."""
        cleaned = super().clean()
        if cleaned is None:
            return None
        samples = cleaned.get("sample")
        if samples is None:
            return cleaned
        project = cleaned.get("project") or self._project_of(samples)
        if project is None:
            return cleaned
        cleaned["project"] = project
        foreign = samples_outside_project(samples, project)
        if foreign:
            self.add_error(
                "sample",
                f"These samples do not belong to project {project}: "
                f"{', '.join(foreign)}.",
            )
        elif not self._may_use(project, samples):
            self.add_error(
                "sample",
                "Choose samples of your projects or of your open orders.",
            )
        return cleaned

    def _project_of(self, samples: QuerySet[Sample]) -> Project | None:
        """Return the one project of *samples*, or add an error."""
        projects = {sample.project for sample in samples}
        if len(projects) == 1 and None not in projects:
            return projects.pop()
        self.add_error(
            "sample",
            "The samples must all belong to one project, or choose the"
            " project.",
        )
        return None

    def _may_use(self, project: Project, samples: QuerySet[Sample]) -> bool:
        """Return True if the user may record data for *samples* here."""
        if self.user is None or is_superuser(self.user):
            return True
        return has_project_perm(self.user, "add", project) or (
            all_order_samples(self.user, [sample.pk for sample in samples])
        )


class RawMeasurementAdmin(
    ExportMixin,
    NestedProjectPermissionMixin,
    ModelAdmin,
):
    """Admin for the RawMeasurement model."""

    form = RawMeasurementAdminForm
    change_form_show_cancel_button = True
    list_fullwidth = True
    warn_unsaved_form = True
    # The measurement's own project, as in the API and the file download.
    # Not a path through sample: that is a ManyToManyField, so such a
    # path never reached a project, and the object checks fell back to the
    # role permission alone, letting a view-only member change and delete.
    project_path = "project"
    # A raw measurement can hold several samples. Through an order, the user
    # sees only those whose samples all are order samples (#363).
    order_path = "sample"
    list_display = [
        "device",
        "accessories",
        "researcher",
        "file",
        "description",
    ]
    # No custom `ordering`: RawMeasurement.sample is a ManyToManyField, and
    # Django's base ModelAdmin.get_queryset() applies `ordering` via
    # .order_by() *before* any .distinct() an override could add. Ordering
    # through sample__location__project/sample__location/sample forces
    # those join columns into the SELECT list (required to support the
    # ORDER BY on a DISTINCT query), which defeats distinct()'s
    # deduplication - any record linked to 2+ samples renders as one
    # changelist row per linked sample. Falls back to BaseModel.Meta's
    # -modified_at/-created_at instead, which doesn't have this problem.

    search_fields = ["description", "sample__identifier"]
    raw_id_fields = ["device", "accessories", "researcher"]
    list_filter_sheet = False
    list_filter_submit = True
    filter_horizontal = ["sample"]
    list_filter = [
        (
            "project",
            VisibleRelatedDropdownFilter,
        ),
        (
            "device",
            RelatedDropdownFilter,
        ),
        (
            "accessories",
            RelatedDropdownFilter,
        ),
        (
            "researcher",
            RelatedDropdownFilter,
        ),
    ]

    def get_queryset(self, request: AuthenticatedHttpRequest) -> QuerySet:
        """Return queryset with device, accessories, and researcher pre-fetched."""
        return (
            super()
            .get_queryset(request)
            .select_related("device", "accessories", "researcher")
        )

    def order_scope(self, request: AuthenticatedHttpRequest) -> Q | None:
        """Return the raw measurements whose samples are all order samples."""
        return Q(pk__in=order_raw_measurements(request.user).values("pk"))

    def order_sample_ids_of(self, obj: Model) -> list[int]:
        """Return the primary keys of the measurement's samples."""
        return list(
            cast("RawMeasurement", obj).sample.values_list("pk", flat=True)
        )

    def _adds_through_orders_only(
        self, request: AuthenticatedHttpRequest
    ) -> bool:
        """Return True if the user can add raw data only through orders."""
        return (
            not request.user.is_superuser
            and not addable_projects(request.user).exists()
        )

    def get_exclude(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self, request: AuthenticatedHttpRequest, obj: Model | None = None
    ) -> list[str]:
        """Hide the project from users who add only through orders.

        The form takes it from the samples instead.
        """
        exclude = list(super().get_exclude(request, obj) or [])
        if self._adds_through_orders_only(request):
            exclude.append("project")
        return exclude

    def get_form(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self,
        request: AuthenticatedHttpRequest,
        obj: Model | None = None,
        change: bool = False,  # noqa: FBT002  # Django's signature
        **kwargs: object,
    ) -> type[forms.ModelForm]:  # type: ignore[type-arg]
        """Give the form the user, for its project check."""
        form = super().get_form(request, obj, change, **kwargs)
        return cast(
            "type[forms.ModelForm]",  # type: ignore[type-arg]
            type(form.__name__, (form,), {"user": request.user}),
        )

    def formfield_for_foreignkey(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self,
        db_field: ForeignKey[Any, Any],
        request: AuthenticatedHttpRequest,
        **kwargs: object,
    ) -> ModelChoiceField[Any] | None:
        """Let the project be left empty: the form then takes the samples'."""
        if db_field.name == "project":
            kwargs["required"] = False
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def formfield_for_manytomany(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self,
        db_field: ManyToManyField[Any, Any],
        request: AuthenticatedHttpRequest,
        **kwargs: object,
    ) -> ModelMultipleChoiceField[Any] | None:
        """On the change form, offer only the samples of the record's project.

        The add form does not know the project before it is chosen, so it
        offers the samples of every project the user can view; the form's
        clean() still rejects a mismatch.
        """
        if db_field.name == "sample":
            object_id = (
                request.resolver_match.kwargs.get("object_id")
                if request.resolver_match
                else None
            )
            if object_id:
                try:
                    project_id = RawMeasurement.objects.values_list(
                        "project_id", flat=True
                    ).get(pk=object_id)
                except (RawMeasurement.DoesNotExist, ValueError):
                    project_id = None
                if project_id:
                    kwargs["queryset"] = accessible_samples(
                        request.user
                    ).filter(project_id=project_id)
        return super().formfield_for_manytomany(db_field, request, **kwargs)


class RawProcessingAdmin(
    ExportMixin,
    NestedProjectPermissionMixin,
    ModelAdmin,
):
    """Admin for the RawProcessing model."""

    change_form_show_cancel_button = True
    list_fullwidth = True
    warn_unsaved_form = True
    project_path = "raw_measurement__project"
    list_display = [
        "raw_measurement",
    ]

    def get_queryset(self, request: AuthenticatedHttpRequest) -> QuerySet:
        """Return queryset with raw_measurement pre-fetched."""
        return super().get_queryset(request).select_related("raw_measurement")


# ======================
# PALEOBOTANY ADMIN
# ======================


class PollenCountInlineFormSet(BaseInlineFormSet):
    """Reject the same taxon twice within one submitted counting.

    PollenCount.clean() catches a duplicate of a row already in the
    database; two new rows for the same taxon in one submission only meet
    here (#285).
    """

    def clean(self) -> None:
        """Add an error to every form that repeats an earlier form's taxon."""
        super().clean()
        seen: set[int] = set()
        for form in self.forms:
            if not form.is_valid() or form.cleaned_data.get("DELETE"):
                continue
            pollen = form.cleaned_data.get("pollen")
            if pollen is None:
                continue
            if pollen.pk in seen:
                form.add_error(
                    "pollen", "This taxon appears twice in this counting."
                )
            seen.add(pollen.pk)


class PollenCountInline(ProjectInlinePermissionMixin, TabularInline):
    """Inline for PollenCount entries within a Counting change form."""

    model = PollenCount
    formset = PollenCountInlineFormSet
    extra = 0


class CountingAdmin(
    SampleContextMixin,
    ExportMixin,
    NestedProjectPermissionMixin,
    ModelAdmin,
):
    """Admin for the Counting model with inline pollen counts."""

    change_form_show_cancel_button = True
    warn_unsaved_form = True
    project_path = "sample__project"
    order_path = "sample"
    inlines = [PollenCountInline]
    list_display = ["type"]
    list_fullwidth = True
    raw_id_fields = ["sample"]


class PollenAdmin(ExportMixin, ModelAdmin):
    """Admin for the Pollen model."""

    change_form_show_cancel_button = True
    list_fullwidth = True
    list_display = ["name", "token", "name_en"]
    search_fields = ["name", "token", "name_en"]
    ordering = ["name"]


# ======================
# GEOCHRONOLOGY ADMIN
# ======================


class LuminescenceDatingAdmin(
    SampleContextMixin,
    ImportFeedbackMixin,
    ImportExportMixin,
    CreatedUpdatedModelAdminMixin,
    NestedProjectPermissionMixin,
    ModelAdmin,
):
    """Admin for LuminescenceDating with tabbed fieldsets and color-coded display columns."""

    resource_classes = [LuminescenceDatingResource]
    project_path = "sample__project"
    order_path = "sample"
    save_on_top = True
    change_form_show_cancel_button = True
    compressed_fields = True
    warn_unsaved_form = True
    list_fullwidth = True
    list_horizontal_scrollbar_top = True
    list_disable_select_all = False

    list_display = [
        "laboratory_id",
        "colored_dating_approach",
        "colored_mineral",
        "age",
        "total_dose_rate",
        "paleodose",
    ]
    # The dashboard links here for ages pending review (#218).
    list_filter = [("data_quality", ChoicesDropdownFilter)]

    raw_id_fields = ["sample", "raw_data"]

    @display(description="Luminescence age [ka]")
    def age(self, obj: LuminescenceDating) -> str:
        """Return formatted age with error, or an em-dash if unavailable."""
        return _format_with_error(obj.luminescence_age, obj.age_error)

    @display(description="Dose rate [Gy/ka]")
    def total_dose_rate(self, obj: LuminescenceDating) -> str:
        """Return formatted dose rate with error, or an em-dash if unavailable."""
        return _format_with_error(obj.dose_rate, obj.dose_rate_error)

    @display(description="Paleodose [Gy]")
    def paleodose(self, obj: LuminescenceDating) -> str:
        """Return formatted palaeodose with error, or an em-dash if unavailable."""
        return _format_with_error(obj.palaeodose_value, obj.palaeodose_error)

    @display(
        label={
            "Quartz": "success",
            "Feldspar": "info",
            "Polymineral": "warning",
            "Other": "default",
        },
        description="Mineral",
    )
    def colored_mineral(self, obj: LuminescenceDating) -> str:
        """Return the mineral type for color-coded label rendering."""
        return obj.mineral

    @display(
        label={
            "Burial dating": "info",
            "Exposure dating": "success",
            "Other": "warning",
        },
        description="Approach",
    )
    def colored_dating_approach(self, obj: LuminescenceDating) -> str:
        """Return the dating approach for color-coded label rendering."""
        return obj.dating_approach

    fieldsets = (
        (
            "Identification",
            {
                "classes": ["tab"],
                "fields": (
                    ("sample", "raw_data"),
                    ("laboratory_id", "sample_id_cll"),
                    ("mineral", "dating_approach"),
                    ("signal", "protocol"),
                ),
            },
        ),
        (
            "Results",
            {
                "classes": ["tab"],
                "fields": (
                    ("luminescence_age", "age_error"),
                    ("palaeodose_value", "palaeodose_error"),
                    ("dose_rate", "dose_rate_error"),
                    "age_model",
                ),
            },
        ),
        (
            "Palaeodose Details",
            {
                "classes": ["tab"],
                "fields": (
                    ("grain_size_min", "grain_size_max"),
                    ("aliquot_size", "aliquot_number_used_for_palaeodose"),
                    ("od_percent", "od_percent_error"),
                    ("od_gy", "od_gy_error"),
                    ("beta_source_calibration", "fading_correction"),
                    (
                        "instrumental_beta_source_error",
                        "uncertainty_beta_source_calibration",
                    ),
                    ("g_value", "g_value_error"),
                    "Lnat_Lsat_ratio",
                ),
            },
        ),
        (
            "Dosimetry",
            {
                "classes": ["tab"],
                "fields": (
                    (
                        "dose_rate_measurement_technique",
                        "dose_rate_calculation_software",
                    ),
                    ("u_ppm", "u_ppm_error"),
                    ("th_ppm", "th_ppm_error"),
                    ("k_percent", "k_percent_error"),
                    (
                        "water_content_for_dating",
                        "water_content_for_dating_error",
                    ),
                    ("a_value", "a_value_error"),
                    ("alpha_dose_rate", "alpha_dose_rate_error"),
                    ("beta_dose_rate", "beta_dose_rate_error"),
                    ("gamma_dose_rate", "gamma_dose_rate_error"),
                    ("cosmic_dose_rate", "cosmic_dose_rate_error"),
                ),
            },
        ),
        (
            "Publication",
            {
                "classes": ["tab"],
                "fields": (
                    ("published", "year_of_publication"),
                    "thesis",
                    "comments",
                    ("data_quality", "quality_note"),
                ),
            },
        ),
    )

    def get_queryset(self, request: AuthenticatedHttpRequest) -> QuerySet:
        """Return queryset with the sample and its project pre-fetched."""
        return super().get_queryset(request).select_related("sample__project")


class RadiocarbonDatingAdmin(
    SampleContextMixin,
    OrderMatchImportMixin,
    ImportFeedbackMixin,
    ImportExportMixin,
    NestedProjectPermissionMixin,
    ModelAdmin,
):
    """Admin for the RadiocarbonDating model."""

    resource_classes = [RadiocarbonDatingResource]
    change_form_show_cancel_button = True
    warn_unsaved_form = True
    project_path = "sample__project"
    order_path = "sample"
    raw_id_fields = ["sample"]
    list_fullwidth = True
    list_display = ["lab_id", "lab", "age", "age_error", "data_quality"]
    # The dashboard links here for ages pending review (#218).
    list_filter = [("data_quality", ChoicesDropdownFilter)]
    ordering = ["-id"]


class CosmogenicNuclideDatingAdmin(
    SampleContextMixin,
    ExportMixin,
    NestedProjectPermissionMixin,
    ModelAdmin,
):
    """Admin for CosmogenicNuclideDating with tabbed fieldsets and color-coded columns."""

    change_form_show_cancel_button = True
    warn_unsaved_form = True
    compressed_fields = True
    project_path = "sample__project"
    order_path = "sample"
    list_fullwidth = True
    list_display = [
        "lab_id",
        "colored_nuclide",
        "colored_approach",
        "colored_exposure_age",
    ]
    search_fields = ["lab_id"]
    ordering = ["-id"]

    autocomplete_fields = ["sample", "raw_data"]

    fieldsets = (
        (
            "Identification",
            {
                "classes": ["tab"],
                "fields": (
                    ("sample", "raw_data"),
                    ("lab_id", "nuclide", "mineral"),
                    "dating_approach",
                ),
            },
        ),
        (
            "Concentration & Standards",
            {
                "classes": ["tab"],
                "fields": (
                    ("nuclide_concentration", "nuclide_concentration_error"),
                    ("ams_standard",),
                    (
                        "normalized_concentration",
                        "normalized_concentration_error",
                    ),
                ),
            },
        ),
        (
            "Results",
            {
                "classes": ["tab"],
                "fields": (
                    (
                        "exposure_age",
                        "exposure_age_error_internal",
                        "exposure_age_error_external",
                    ),
                    ("burial_age", "burial_age_error"),
                    ("denudation_rate", "denudation_rate_error"),
                ),
            },
        ),
        (
            "Production & Shielding",
            {
                "classes": ["tab"],
                "fields": (
                    ("scaling_method", "calculation_software"),
                    ("production_rate", "production_rate_error"),
                    ("spallation_production_rate", "muon_production_rate"),
                    (
                        "topographic_shielding",
                        "self_shielding",
                        "snow_shielding",
                    ),
                    ("combined_shielding",),
                    ("erosion_rate_assumed", "inheritance"),
                ),
            },
        ),
        (
            "Error Budget",
            {
                "classes": ["tab"],
                "fields": (
                    (
                        "error_ams",
                        "error_muon",
                        "error_production_rate",
                        "error_total",
                    ),
                ),
            },
        ),
        (
            "Publication",
            {
                "classes": ["tab"],
                "fields": (
                    ("published", "year_of_publication", "thesis"),
                    "comments",
                ),
            },
        ),
    )

    @display(
        label={
            "10Be": "info",
            "26Al": "warning",
            "36Cl": "success",
            "3He": "danger",
            "21Ne": "danger",
            "14C": "danger",
        },
        description="Nuclide",
    )
    def colored_nuclide(self, obj: CosmogenicNuclideDating) -> str:
        """Return the nuclide symbol for color-coded label rendering."""
        return obj.nuclide

    @display(
        label={
            "exposure": "success",
            "burial": "warning",
            "denudation": "info",
        },
        description="Approach",
    )
    def colored_approach(self, obj: CosmogenicNuclideDating) -> str:
        """Return the dating approach for color-coded label rendering."""
        return obj.dating_approach

    @display(description="Exposure age [ka]")
    def colored_exposure_age(self, obj: CosmogenicNuclideDating) -> str:
        """Return formatted exposure age with external error, or an em-dash if absent."""
        if obj.exposure_age is None:
            return "—"
        err = (
            f" ± {obj.exposure_age_error_external}"
            if obj.exposure_age_error_external
            else ""
        )
        return f"{obj.exposure_age}{err}"


admin.site.register(CosmogenicNuclideDating, CosmogenicNuclideDatingAdmin)


# ======================
# SEDIMENTOLOGY ADMIN
# ======================


class GenericMeasurementResource(resources.ModelResource):
    """Import/export resource for GenericMeasurement."""

    class Meta:
        """Resource metadata for GenericMeasurement."""

        model = GenericMeasurement

        skip_diff = True
        import_id_fields = ("sample",)


class GeochemistryParameterResource(resources.ModelResource):
    """Import/export resource for Parameter."""

    class Meta:
        """Resource metadata for Parameter."""

        model = Parameter


class GrainSizeImportForm(forms.ModelForm):
    """ModelForm for GrainSize that accepts an optional .av file upload."""

    file = forms.FileField(required=False)

    def clean_file(self) -> object:
        """Validate the uploaded file is a non-empty .av file within the size limit."""
        file = self.cleaned_data.get("file")

        if not file:
            return file

        if not file.name.lower().endswith(".$av"):
            raise ValidationError(
                _("Invalid file type. Only .$av files are allowed."),
            )

        max_size_mb = 10
        if file.size > max_size_mb * 1024 * 1024:
            raise ValidationError(
                _(
                    "File size (%(size).1fMB) exceeds maximum allowed size of %(max)sMB.",
                )
                % {"size": file.size / (1024 * 1024), "max": max_size_mb},
            )

        try:
            file.seek(0)
            content = file.read()
            file.seek(0)
        except OSError as e:
            raise ValidationError(_("Unable to read file: %s") % e) from None
        if not content:
            raise ValidationError(_("File is empty or corrupted."))

        # Parse here rather than in save_model: at that point the form is
        # already valid and a parse error can only surface as a 500 (#241).
        # The result is kept for GrainSizeAdmin.process_file.
        parsed = parse_mps_lines(
            content.decode("latin-1", errors="ignore").splitlines()
        )
        try:
            mean_concentration(parsed)
        except ValueError:
            raise ValidationError(
                _(
                    "This file contains no concentration data. "
                    "Is it a Sympatec .$av export?"
                ),
            ) from None
        self.parsed_av = parsed

        return file

    class Meta:
        """Form metadata for GrainSizeImportForm."""

        model = GrainSize
        fields = [*GRAIN_SIZE_INPUT_FIELDS, *GRAIN_SIZE_STATS_FIELDS]


_SAMPLE_CONC_MIN = (
    6  # Sympatec Helios optimal range: 6–20 % (volume concentration)
)
_SAMPLE_CONC_MAX = 20


class GrainSizeAdmin(
    SampleContextMixin,
    ImportFeedbackMixin,
    ImportExportMixin,
    NestedProjectPermissionMixin,
    ModelAdmin,
):
    """Admin for GrainSize with file import, ISO 14688-1 fraction display, and a plot tab."""

    resource_classes = [GrainSizeResource]
    change_form_show_cancel_button = True
    warn_unsaved_form = True
    compressed_fields = True
    project_path = "sample__project"
    order_path = "sample"
    form = GrainSizeImportForm

    list_fullwidth = True
    list_display = ["colored_method", "colored_sample_concentration"]
    autocomplete_fields = ["sample", "raw_data"]

    readonly_fields = [
        "source",
        "classes_summary",
        "measured_data_summary",
        "colored_sample_concentration",
        "clay",
        "fine_silt",
        "medium_silt",
        "coarse_silt",
        "fine_sand",
        "medium_sand",
        "coarse_sand",
        "gravel",
        "plot",
    ]

    _STAT_FIELDS = [
        "mean",
        "mode",
        "median",
        "std",
        "skew",
        "kurtosis",
        "fwmean",
        "fwmedian",
        "fwsd",
        "fwskew",
        "fwkurt",
    ]

    fieldsets = (
        (
            "Identification",
            {
                "classes": ["tab"],
                "fields": (
                    ("sample", "raw_data"),
                    ("method", "sample_weight"),
                    "source",
                ),
            },
        ),
        (
            "Import",
            {
                "classes": ["tab"],
                "fields": (
                    "file",
                    "classes_summary",
                    "measured_data_summary",
                    "colored_sample_concentration",
                ),
            },
        ),
        (
            "Fractions",
            {
                "classes": ["tab"],
                "description": (
                    "Volume percentages per class after DIN EN ISO 14688-1: "
                    "clay < 2 µm, silt 2 to 63 µm and sand 63 to 2000 µm, "
                    "each split into fine, medium and coarse at 6.3 / 20 µm "
                    "and 200 / 630 µm; gravel above 2000 µm."
                ),
                "fields": (
                    ("clay", "fine_silt", "medium_silt", "coarse_silt"),
                    ("fine_sand", "medium_sand", "coarse_sand", "gravel"),
                ),
            },
        ),
        (
            "Statistics — Standard",
            {
                "classes": ["tab"],
                "fields": (
                    ("mean", "median", "mode"),
                    ("std", "skew", "kurtosis"),
                ),
            },
        ),
        (
            "Statistics — Folk & Ward",
            {
                "classes": ["tab"],
                "fields": (
                    ("fwmean", "fwmedian"),
                    ("fwsd", "fwskew", "fwkurt"),
                ),
            },
        ),
        (
            "Plot",
            {
                "classes": ["tab"],
                "fields": ("plot",),
            },
        ),
    )

    def get_readonly_fields(
        self,
        request: AuthenticatedHttpRequest,
        obj: GrainSize | None = None,
    ) -> list:
        """Make statistics fields read-only when grain size was imported from a file."""
        readonly = list(super().get_readonly_fields(request, obj))
        if obj and obj.source == "file":
            readonly += [f for f in self._STAT_FIELDS if f not in readonly]
        return readonly

    @display(
        label={"L": "success", "C": "info", "S": "warning"},
        description="Method",
    )
    def colored_method(self, obj: GrainSize) -> str:
        """Return the measurement method for color-coded label rendering."""
        return obj.method

    @display(description="Sample concentration [%]")
    def colored_sample_concentration(self, obj: GrainSize) -> str:
        """Return a colour-highlighted HTML span for the sample concentration value."""
        if obj.sample_concentration is None:
            return "N/A"
        color = (
            "success"
            if _SAMPLE_CONC_MIN <= obj.sample_concentration <= _SAMPLE_CONC_MAX
            else "danger"
        )
        color = (
            color
            if color in {"success", "danger", "warning", "info"}
            else "danger"
        )
        rounded = round(obj.sample_concentration, 1)
        return mark_safe(  # noqa: S308  # nosec B703, B308 — color is whitelist-validated, rounded is float
            f'<span class="text-{color}-600 dark:text-{color}-400 font-semibold">{rounded} %</span>',
        )

    @admin.display(description="Classes")
    def classes_summary(self, obj: GrainSize) -> str:
        """Return a summary of the grain-size class boundaries."""
        if not obj.classes:
            return "—"
        n = len(obj.classes)
        mn = min(obj.classes)
        mx = max(obj.classes)
        return f"{n} classes, {mn}–{mx} µm"

    @admin.display(description="Measured data")
    def measured_data_summary(self, obj: GrainSize) -> str:
        """Return a summary of the measured data points and their total."""
        if not obj.measured_data:
            return "—"
        n = len(obj.measured_data)
        total = sum(obj.measured_data)
        return f"{n} data points, sum = {round(total, 1)}"

    def save_model(
        self,
        request: AuthenticatedHttpRequest,
        obj: GrainSize,
        form: Any,
        change: bool,
    ) -> None:
        """Import the .$av file parsed by the form before delegating to super."""
        if form.cleaned_data.get("file"):
            self.process_file(form.parsed_av, obj)
            obj.source = "file"
            self.message_user(
                request,
                "File uploaded and processed successfully.",
                messages.SUCCESS,
            )
        super().save_model(request, obj, form, change)

    def process_file(self, parsed: dict, obj: GrainSize) -> None:
        """Populate obj from the parsed file (GrainSizeImportForm.clean_file)."""
        grain_size_instance = GrainSize.from_parsed(
            parsed,
            obj.sample,
            obj.method,
        )

        obj.classes = grain_size_instance.classes
        obj.measured_data = grain_size_instance.measured_data
        obj.mean = grain_size_instance.mean
        obj.mode = grain_size_instance.mode
        obj.median = grain_size_instance.median
        obj.std = grain_size_instance.std
        obj.skew = grain_size_instance.skew
        obj.kurtosis = grain_size_instance.kurtosis
        obj.fwmean = grain_size_instance.fwmean
        obj.fwmedian = grain_size_instance.fwmedian
        obj.fwsd = grain_size_instance.fwsd
        obj.fwskew = grain_size_instance.fwskew
        obj.fwkurt = grain_size_instance.fwkurt
        obj.sample_concentration = grain_size_instance.sample_concentration

    def plot(self, obj: GrainSize) -> str:
        """Render a log-scale grain size distribution chart as an inline base64 PNG."""
        if not obj.measured_data or not obj.classes:
            return "No data available for plotting."
        fig, ax = plt.subplots(figsize=(30, 10))
        ax.plot(obj.classes, obj.measured_data, marker="")
        ax.set_xscale("log")
        ax.set_xlim(0.04, 2000)
        ax.set_xlabel("Grain Size (μm)", fontsize=21)
        ax.set_ylabel("GSD (%)", fontsize=21)
        ax.tick_params(axis="both", which="major", labelsize=12)
        for x in [0.2, 0.63, 2, 6.3, 20, 63, 200, 630]:
            ax.axvline(x=x, color="black", linestyle="--", linewidth=0.5)
            ax.text(
                x=x,
                y=-0.1,
                s=str(x),
                fontsize=21,
                verticalalignment="top",
                horizontalalignment="center",
                transform=ax.get_xaxis_transform(),
            )
        buf = io.BytesIO()
        plt.savefig(buf, format="png")
        plt.close(fig)
        buf.seek(0)
        image_base64 = base64.b64encode(buf.read()).decode("utf-8")
        return mark_safe(  # noqa: S308  # nosec B703, B308 — base64-encoded matplotlib PNG, no user input
            f'<img src="data:image/png;base64,{image_base64}" />',
        )

    plot.short_description = "Grain size distribution"


class GenericMeasurementAdmin(
    SampleContextMixin,
    ExportMixin,
    NestedProjectPermissionMixin,
    ModelAdmin,
):
    """Admin for GenericMeasurement with import/export and value-with-error display."""

    change_form_show_cancel_button = True
    warn_unsaved_form = True
    compressed_fields = True
    project_path = "sample__project"
    order_path = "sample"
    resource_classes = [GenericMeasurementResource]

    list_display = ["parameter__token", "method", "value_with_error"]
    list_fullwidth = True
    autocomplete_fields = ["sample", "parameter", "method"]
    raw_id_fields = ["raw_data", "measurement_series"]

    fieldsets = (
        (
            "Identification",
            {
                "classes": ["tab"],
                "fields": (
                    ("sample", "method"),
                    ("parameter", "sample_weight"),
                    ("raw_data", "measurement_series"),
                ),
            },
        ),
        (
            "Result",
            {
                "classes": ["tab"],
                "fields": (("value", "error"),),
            },
        ),
    )

    @admin.display(description="Value")
    def value_with_error(self, obj: GenericMeasurement) -> str:
        """Return the measured value formatted with its error, or an em-dash if absent."""
        if obj.value is None:
            return "—"
        if obj.error:
            return f"{round(obj.value, 4)} ± {round(obj.error, 4)}"
        return str(round(obj.value, 4))

    def get_queryset(self, request: AuthenticatedHttpRequest) -> QuerySet:
        """Return queryset with method and parameter pre-fetched."""
        return (
            super().get_queryset(request).select_related("method", "parameter")
        )


class ParameterAdmin(ExportMixin, ModelAdmin):
    """Admin for the Parameter model."""

    change_form_show_cancel_button = True
    list_fullwidth = True
    list_display = ["token", "id", "unit"]
    search_fields = ["token"]
    ordering = ["token"]
    resource_classes = [GeochemistryParameterResource]


class MicroXRFElementInline(ProjectInlinePermissionMixin, TabularInline):
    """Inline for MicroXRFElementMap entries with thumbnail preview."""

    model = MicroXRFElementMap
    show_title = False
    readonly_fields = ["preview"]
    fields = ["element", "raster_file", "preview"]
    extra = 0

    def preview(self, obj: MicroXRFElementMap) -> str:
        """Render a 120 px thumbnail of the element map raster file."""
        if not (
            obj.raster_file
            and obj.raster_file.name
            and obj.raster_file.name.lower().endswith((".tif", ".tiff"))
        ):
            return "No preview"
        try:
            with obj.raster_file.open("rb") as f:
                img = Image.open(f)
                img.thumbnail((120, 120))
                if img.mode == "F":
                    img = _normalize_float_image(img)
                elif img.mode not in ("L", "RGB"):
                    img = img.convert("RGB")
                buf = io.BytesIO()
                img.save(buf, format="PNG")
                image_base64 = base64.b64encode(buf.getvalue()).decode("utf-8")
                return mark_safe(  # noqa: S308  # nosec B703, B308 — base64-encoded PIL PNG, no user input
                    f'<img src="data:image/png;base64,{image_base64}" style="max-width:120px; max-height:120px;" />',
                )
        except Exception:
            logger.warning(
                "Failed to render MicroXRF preview for element map %s",
                obj.pk,
                exc_info=True,
            )
            return "Preview unavailable — see server logs for details."

    preview.short_description = "Thumbnail"


@admin.register(MicroXRFMeasurement)
class MicroXRFAdmin(
    SampleContextMixin,
    ExportMixin,
    NestedProjectPermissionMixin,
    ModelAdmin,
):
    """Admin for MicroXRFMeasurement with element map inlines."""

    change_form_show_cancel_button = True
    project_path = "sample__project"
    order_path = "sample"
    list_fullwidth = True
    list_display = ["measurement_date", "method"]
    raw_id_fields = ["sample"]
    inlines = [MicroXRFElementInline]

    def get_queryset(self, request: AuthenticatedHttpRequest) -> QuerySet:
        """Return queryset with method pre-fetched."""
        return super().get_queryset(request).select_related("method")


class MeasurementSeriesAdmin(ModelAdmin):
    """Admin for the MeasurementSeries model."""

    change_form_show_cancel_button = True
    list_fullwidth = True
    list_display = ["id", "datetime"]
    ordering = ["-datetime"]
    search_fields = ["id"]


admin.site.register(Algorithm, AlgorithmAdmin)
admin.site.register(GrainSize, GrainSizeAdmin)
admin.site.register(GenericMeasurement, GenericMeasurementAdmin)
admin.site.register(MeasurementSeries, MeasurementSeriesAdmin)
admin.site.register(Parameter, ParameterAdmin)
admin.site.register(Counting, CountingAdmin)
admin.site.register(Pollen, PollenAdmin)
admin.site.register(LuminescenceDating, LuminescenceDatingAdmin)
admin.site.register(RadiocarbonDating, RadiocarbonDatingAdmin)
admin.site.register(RawMeasurement, RawMeasurementAdmin)
admin.site.register(RawProcessing, RawProcessingAdmin)
