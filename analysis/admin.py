"""Django admin registrations for the analysis app."""

from __future__ import annotations

import base64
import io
import logging
from typing import TYPE_CHECKING, Any, cast

from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.forms.models import BaseInlineFormSet
from django.http import HttpResponseRedirect
from django.shortcuts import redirect
from django.urls import NoReverseMatch, reverse
from django.utils.formats import date_format
from django.utils.html import format_html_join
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
from prototype.models import Organisation

from .access import order_raw_measurements
from .av_parser import mean_concentration, parse_av_lines
from .display import (
    AGE_PLACES,
    PERCENT_PLACES,
    Figure,
    count_bars,
    distribution_svg,
    format_number,
    format_with_error,
    fraction_bars,
    statistics_table,
    texture_figures,
)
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
from .resources import (
    CosmogenicNuclideDatingResource,
    GrainSizeResource,
    LuminescenceDatingResource,
    RadiocarbonDatingResource,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from django.db.models import ForeignKey, ManyToManyField, Model, QuerySet
    from django.forms import ModelChoiceField, ModelMultipleChoiceField
    from django.http import HttpResponse

    from field_data.models import Sample
    from prototype.mixins import AuthenticatedHttpRequest
    from prototype.models import Project

logger = logging.getLogger(__name__)


def _normalize_float_image(img: Image.Image) -> Image.Image:
    """Convert a 32-bit float raster to 8-bit greyscale for display."""
    import numpy as np

    arr = np.array(img)
    arr = arr - arr.min()
    if arr.max() > 0:
        arr = arr / arr.max()
    return Image.fromarray((arr * 255).astype("uint8"), mode="L")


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
    - get_readonly_fields / get_form: adding from a sample's tab shows the
      sample as text and saves the record to it (#409).
    - change_form_outer_before_template / measurement_summary: above the
      form, a link to its fields in the documentation and the record's key
      figures (#409).
    - response_add / response_change: after saving, return to the Sample form.
    - get_list_display / get_list_filter / get_search_fields: the list of
      all rows names each row's sample and filters by project and sample;
      a sample's tab lists only its few rows, without filters or search
      (#219).
    """

    list_filter_sheet = False
    list_filter_submit = True
    warn_unsaved_form = True
    # The link to the fields in the documentation, then the key figures
    # from measurement_summary() (#409).
    change_form_outer_before_template = (
        "admin/analysis/measurement_header.html"
    )

    def _is_sample_scoped(self, request: AuthenticatedHttpRequest) -> bool:
        url_name = (
            getattr(getattr(request, "resolver_match", None), "url_name", "")
            or ""
        )
        return url_name.startswith("field_data_sample_")

    def get_list_display(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self, request: AuthenticatedHttpRequest
    ) -> Sequence[Any]:
        """The type's columns, after the sample outside a sample's tab.

        On a sample's tab the first column, which links to the record, is
        followed by the key figures (#417).
        """
        columns = list(super().get_list_display(request))
        if self._is_sample_scoped(request):
            return [columns[0], "key_figures"]
        return ["sample", *columns]

    def measurement_figures(self, obj: Model) -> list[Figure]:
        """The key figures of a record, for the list on a sample's tab."""
        figures: list[Figure] = self.measurement_summary(obj).get(
            "figures", []
        )
        return figures

    @admin.display(description="Results")
    def key_figures(self, obj: Model) -> str:
        """The record's key figures in one cell (#417)."""
        figures = self.measurement_figures(obj)
        if not figures:
            return "—"
        return format_html_join(
            " ",
            '<span class="mr-3 whitespace-nowrap"><span class="text-font-subtle-light dark:text-font-subtle-dark">{}</span> <span class="font-semibold tabular-nums">{}</span></span>',
            (
                (
                    f"{figure.label} [{figure.unit}]"
                    if figure.unit
                    else figure.label,
                    figure.value,
                )
                for figure in figures
            ),
        )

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
        if self._is_sample_scoped(request) and not self._may_add_to(
            request, self._scoped_sample_pk(request)
        ):
            raise PermissionDenied
        return super().add_view(request, form_url, extra_context)

    def _scoped_sample_pk(self, request: AuthenticatedHttpRequest) -> int:
        """The sample of a sample-scoped URL."""
        return int(request.resolver_match.kwargs["sample_pk"])  # type: ignore[union-attr]  # only called on sample-scoped URLs, which resolved

    def _may_add_to(
        self, request: AuthenticatedHttpRequest, sample_pk: int
    ) -> bool:
        """Whether the sample is one the form's sample field would offer."""
        return sample_pk in self.samples_open_for_adding(request, [sample_pk])

    def samples_open_for_adding(
        self, request: AuthenticatedHttpRequest, sample_pks: Iterable[int]
    ) -> set[int]:
        """Those of *sample_pks* whose tab lets the user add a record.

        A sample-scoped add form shows the sample as text, so the choices of
        that field, which follow the user's add_project permissions and
        open orders, are checked here instead (#409). The order page asks
        for all its samples at once (#414).
        """
        if not self.has_add_permission(request):  # type: ignore[misc]  # SampleContextMixin runs as part of a ModelAdmin
            return set()
        field = self.formfield_for_foreignkey(  # type: ignore[misc]  # SampleContextMixin runs as part of a ModelAdmin
            self.model._meta.get_field("sample"), request
        )
        if field is None:
            return set()
        return set(
            field.queryset.filter(pk__in=list(sample_pks)).values_list(  # type: ignore[attr-defined]  # a ModelChoiceField
                "pk", flat=True
            )
        )

    def measurement_summary(self, obj: Model) -> dict[str, Any]:
        """Key figures and an optional bar list of a saved record.

        Keys: "figures" (list of Figure), "bars_title" and "bars" (list of
        Bar). Each measurement admin fills in its own.
        """
        del obj
        return {}

    def render_change_form(  # type: ignore[override]  # noqa: PLR0913, PLR0917  # Django's signature; narrowed request param, see AuthenticatedHttpRequest (prototype/mixins.py)
        self,
        request: AuthenticatedHttpRequest,
        context: dict[str, Any],
        add: bool = False,  # noqa: FBT002  # Django signature
        change: bool = False,  # noqa: FBT002  # Django signature
        form_url: str = "",
        obj: Model | None = None,
    ) -> HttpResponse:
        """Give the header the key figures of a saved record (#409)."""
        if obj is not None and obj.pk is not None:
            context["measurement_summary"] = self.measurement_summary(obj)
        return super().render_change_form(  # type: ignore[misc]  # SampleContextMixin runs as part of a ModelAdmin
            request, context, add, change, form_url, obj
        )

    def get_readonly_fields(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self, request: AuthenticatedHttpRequest, obj: Model | None = None
    ) -> Sequence[str]:
        """The sample is given, not chosen, when adding from its tab."""
        fields = list(super().get_readonly_fields(request, obj))
        if obj is None and self._is_sample_scoped(request):
            fields.append("sample")
        return fields

    def get_form(  # type: ignore[override]  # narrowed request param — see AuthenticatedHttpRequest's docstring (prototype/mixins.py) for why this is safe here
        self,
        request: AuthenticatedHttpRequest,
        obj: Model | None = None,
        change: bool = False,  # noqa: FBT002  # Django's signature
        **kwargs: object,
    ) -> type[forms.ModelForm]:  # type: ignore[type-arg]
        """On a sample's tab, a new record belongs to that sample from the start.

        The read-only sample field then shows it, and validation sees it.
        """
        form = super().get_form(request, obj, change, **kwargs)  # type: ignore[misc]  # SampleContextMixin runs as part of a ModelAdmin
        if obj is not None or not self._is_sample_scoped(request):
            return form  # type: ignore[no-any-return]
        sample_pk = self._scoped_sample_pk(request)

        def __init__(  # noqa: N807  # the form class's constructor
            form_self: forms.ModelForm,  # type: ignore[type-arg]
            *args: Any,
            **init_kwargs: Any,
        ) -> None:
            form.__init__(form_self, *args, **init_kwargs)
            form_self.instance.sample_id = sample_pk

        return cast(
            "type[forms.ModelForm]",  # type: ignore[type-arg]
            type(form.__name__, (form,), {"__init__": __init__}),
        )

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
    autocomplete_fields = ["device", "accessories", "researcher"]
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
    project_path = "sample__project"
    order_path = "sample"
    inlines = [PollenCountInline]
    autocomplete_fields = ["sample", "raw_data"]
    list_display = ["type"]
    # Pairs side by side (#409).
    fields = (("sample", "raw_data"), "type")
    list_fullwidth = True

    def measurement_summary(self, obj: Model) -> dict[str, Any]:
        """The kind of counts, their total and the counts per taxon."""
        counting = cast("Counting", obj)
        counts = [
            (str(row.pollen), row.number)
            for row in PollenCount.objects.filter(
                counting=counting
            ).select_related("pollen")
        ]
        return {
            "figures": [
                Figure("Type", counting.get_type_display()),  # pyright: ignore[reportAttributeAccessIssue]  # Django-generated choices-field accessor
                Figure(
                    "Total", format_number(sum(number for _, number in counts))
                ),
            ],
            "bars_title": "Pollen spectrum",
            "bars": count_bars(counts),
        }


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
    list_fullwidth = True
    list_horizontal_scrollbar_top = True
    list_disable_select_all = False

    autocomplete_fields = ["sample", "raw_data"]
    list_display = [
        "laboratory_id",
        "colored_dating_approach",
        "colored_mineral",
        "age",
        "total_dose_rate",
        "palaeodose",
    ]
    # The dashboard links here for ages pending review (#218).
    list_filter = [("data_quality", ChoicesDropdownFilter)]

    @display(description="Luminescence age [ka]")
    def age(self, obj: LuminescenceDating) -> str:
        """Return formatted age with error, or an em-dash if unavailable."""
        return format_with_error(
            obj.luminescence_age, obj.age_error, AGE_PLACES
        )

    @display(description="Dose rate [Gy/ka]")
    def total_dose_rate(self, obj: LuminescenceDating) -> str:
        """Return formatted dose rate with error, or an em-dash if unavailable."""
        return format_with_error(obj.dose_rate, obj.dose_rate_error)

    @display(description="Palaeodose [Gy]")
    def palaeodose(self, obj: LuminescenceDating) -> str:
        """Return formatted palaeodose with error, or an em-dash if unavailable."""
        return format_with_error(obj.palaeodose_value, obj.palaeodose_error)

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
                    # The review of this result (#409).
                    "data_quality",
                    "quality_note",
                ),
            },
        ),
        (
            "Palaeodose details",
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
                    ("published", "year_of_publication", "thesis"),
                    "comments",
                ),
            },
        ),
    )

    def get_queryset(self, request: AuthenticatedHttpRequest) -> QuerySet:
        """Return queryset with the sample and its project pre-fetched."""
        return super().get_queryset(request).select_related("sample__project")

    def measurement_summary(self, obj: Model) -> dict[str, Any]:
        """Age, palaeodose, dose rate, OD and data quality."""
        dating = cast("LuminescenceDating", obj)
        return {
            "figures": [
                Figure(
                    "Age",
                    format_with_error(
                        dating.luminescence_age, dating.age_error, AGE_PLACES
                    ),
                    "ka",
                ),
                Figure(
                    "Palaeodose",
                    format_with_error(
                        dating.palaeodose_value, dating.palaeodose_error
                    ),
                    "Gy",
                ),
                Figure(
                    "Dose rate",
                    format_with_error(
                        dating.dose_rate, dating.dose_rate_error
                    ),
                    "Gy/ka",
                ),
                Figure(
                    "OD",
                    format_with_error(
                        dating.od_percent,
                        dating.od_percent_error,
                        PERCENT_PLACES,
                    ),
                    "%",
                ),
                Figure("Data quality", dating.get_data_quality_display()),  # pyright: ignore[reportAttributeAccessIssue]  # Django-generated choices-field accessor
            ]
        }


def _offer_labs(form: forms.ModelForm[Any]) -> None:
    """Narrow the form's organisation to the labs and the lab already set.

    Only the form narrows the choice: an order's lab result import stores
    the order's organisation, whatever its kind (#407).
    """
    field = form.fields.get("organisation")
    if isinstance(field, forms.ModelChoiceField):
        current = form.instance.organisation_id  # pyright: ignore[reportAttributeAccessIssue]  # Django-generated FK _id shadow attribute; no mypy-plugin support in basedpyright
        field.queryset = Organisation.objects.filter(
            Q(kind="lab") | Q(pk=current)
        )


class RadiocarbonDatingAdminForm(forms.ModelForm):
    """ModelForm for RadiocarbonDating: the lab is one of the labs (#407)."""

    class Meta:
        """Form metadata."""

        model = RadiocarbonDating
        fields = "__all__"  # noqa: DJ007 — admin form; fields control visibility

    def __init__(
        self, *args: Any, **kwargs: Any
    ) -> None:  # ModelForm's arguments
        """Offer the labs and the current lab."""
        super().__init__(*args, **kwargs)
        _offer_labs(self)


class CosmogenicNuclideDatingAdminForm(forms.ModelForm):
    """ModelForm for CosmogenicNuclideDating: the lab is one of the labs (#463)."""

    class Meta:
        """Form metadata."""

        model = CosmogenicNuclideDating
        fields = "__all__"  # noqa: DJ007 — admin form; fields control visibility

    def __init__(
        self, *args: Any, **kwargs: Any
    ) -> None:  # ModelForm's arguments
        """Offer the labs and the current lab."""
        super().__init__(*args, **kwargs)
        _offer_labs(self)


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
    form = RadiocarbonDatingAdminForm
    change_form_show_cancel_button = True
    project_path = "sample__project"
    order_path = "sample"
    list_fullwidth = True
    autocomplete_fields = ["sample", "raw_data"]
    list_display = [
        "lab_id",
        "organisation",
        "age",
        "age_error",
        "data_quality",
    ]
    # Pairs side by side (#409).
    fields = (
        ("sample", "raw_data"),
        ("organisation", "lab_id"),
        ("age", "age_error"),
        "data_quality",
        "quality_note",
    )
    # The dashboard links here for ages pending review (#218).
    list_filter = [
        ("data_quality", ChoicesDropdownFilter),
        ("organisation", RelatedDropdownFilter),
    ]
    ordering = ["-id"]

    def measurement_summary(self, obj: Model) -> dict[str, Any]:
        """Age and data quality."""
        dating = cast("RadiocarbonDating", obj)
        return {
            "figures": [
                Figure(
                    "Age",
                    format_with_error(
                        dating.age, dating.age_error, AGE_PLACES
                    ),
                    "ka",
                ),
                Figure("Data quality", dating.get_data_quality_display()),  # pyright: ignore[reportAttributeAccessIssue]  # Django-generated choices-field accessor
            ]
        }


class CosmogenicNuclideDatingAdmin(
    SampleContextMixin,
    ExportMixin,
    NestedProjectPermissionMixin,
    ModelAdmin,
):
    """Admin for CosmogenicNuclideDating with tabbed fieldsets and color-coded columns."""

    resource_classes = [CosmogenicNuclideDatingResource]
    form = CosmogenicNuclideDatingAdminForm
    change_form_show_cancel_button = True
    project_path = "sample__project"
    order_path = "sample"
    list_fullwidth = True
    list_display = [
        "lab_id",
        "organisation",
        "colored_nuclide",
        "colored_approach",
        "colored_exposure_age",
    ]
    list_filter = [("organisation", RelatedDropdownFilter)]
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
                    ("organisation", "lab_id"),
                    ("nuclide", "mineral", "dating_approach"),
                ),
            },
        ),
        (
            "Concentration and standards",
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
            "Production and shielding",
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
            "Error budget",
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
        return format_with_error(
            obj.exposure_age, obj.exposure_age_error_external, AGE_PLACES
        )

    def measurement_summary(self, obj: Model) -> dict[str, Any]:
        """The nuclide, then the result its dating approach gives."""
        dating = cast("CosmogenicNuclideDating", obj)
        results = {
            "exposure": Figure(
                "Exposure age",
                format_with_error(
                    dating.exposure_age,
                    dating.exposure_age_error_external,
                    AGE_PLACES,
                ),
                "ka",
            ),
            "burial": Figure(
                "Burial age",
                format_with_error(
                    dating.burial_age, dating.burial_age_error, AGE_PLACES
                ),
                "ka",
            ),
            "denudation": Figure(
                "Denudation rate",
                format_with_error(
                    dating.denudation_rate, dating.denudation_rate_error
                ),
                "mm/ka",
            ),
        }
        shown = (
            [results[dating.dating_approach]]
            if dating.dating_approach in results
            else list(results.values())
        )
        return {
            "figures": [
                Figure("Nuclide", dating.get_nuclide_display() or "—"),  # pyright: ignore[reportAttributeAccessIssue]  # Django-generated choices-field accessor
                *shown,
            ]
        }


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
    """ModelForm for GrainSize that accepts an optional Beckman Coulter .$av file."""

    file = forms.FileField(required=False)

    def clean_file(self) -> object:
        """Validate the uploaded file is a non-empty .$av file within the size limit."""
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
        parsed = parse_av_lines(
            content.decode("latin-1", errors="ignore").splitlines()
        )
        try:
            mean_concentration(parsed)
        except ValueError:
            raise ValidationError(
                _(
                    "This file contains no concentration data. "
                    "Is it a Beckman Coulter .$av file?"
                ),
            ) from None
        self.parsed_av = parsed

        return file

    class Meta:
        """Form metadata for GrainSizeImportForm."""

        model = GrainSize
        fields = [*GRAIN_SIZE_INPUT_FIELDS, *GRAIN_SIZE_STATS_FIELDS]


# Range of the sample concentration shown in green: the optimal range of the
# Beckman Coulter instrument that writes the .$av files. It applies to every
# grain size analysis, whatever instrument measured it, until the range
# belongs to the device.
_SAMPLE_CONC_MIN = 6
_SAMPLE_CONC_MAX = 20


class GrainSizeAdmin(
    SampleContextMixin,
    ImportFeedbackMixin,
    ImportExportMixin,
    NestedProjectPermissionMixin,
    ModelAdmin,
):
    """Admin for GrainSize with file import.

    Fractions, distribution and statistics are shown above the form, not
    entered: the statistics come from the imported .$av file or, with #195,
    from SedStat (#417).
    """

    resource_classes = [GrainSizeResource]
    change_form_show_cancel_button = True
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
    )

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

    def measurement_figures(self, obj: Model) -> list[Figure]:
        """Clay, silt, sand and gravel, without the chart and tables."""
        analysis = cast("GrainSize", obj)
        return texture_figures(analysis) if analysis.clay is not None else []

    def measurement_summary(self, obj: Model) -> dict[str, Any]:
        """Texture classes, the distribution beside its fractions, statistics."""
        analysis = cast("GrainSize", obj)
        # The statistics card is always there, with "—" for values not
        # stored (#417).
        summary: dict[str, Any] = {
            "statistics": statistics_table(analysis),
            "statistics_card": True,
        }
        if analysis.clay is not None:
            summary |= {
                "figures": texture_figures(analysis),
                "bars_title": "Fractions (DIN EN ISO 14688-1)",
                "bars": fraction_bars(analysis),
            }
        if analysis.classes and analysis.measured_data:
            summary |= {
                "chart_title": "Grain size distribution",
                "chart": distribution_svg(
                    analysis.classes, analysis.measured_data
                ),
            }
        return summary


class GenericMeasurementAdmin(
    SampleContextMixin,
    ExportMixin,
    NestedProjectPermissionMixin,
    ModelAdmin,
):
    """Admin for GenericMeasurement with import/export and value-with-error display."""

    change_form_show_cancel_button = True
    project_path = "sample__project"
    order_path = "sample"
    resource_classes = [GenericMeasurementResource]

    autocomplete_fields = [
        "sample",
        "raw_data",
        "parameter",
        "method",
        "measurement_series",
    ]
    list_display = ["parameter__token", "method", "value_with_error"]
    list_fullwidth = True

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
        """The value with its error, in the parameter's unit."""
        return format_with_error(obj.value, obj.error)

    def get_queryset(self, request: AuthenticatedHttpRequest) -> QuerySet:
        """Return queryset with method and parameter pre-fetched."""
        return (
            super().get_queryset(request).select_related("method", "parameter")
        )

    def measurement_summary(self, obj: Model) -> dict[str, Any]:
        """The value with its error, labelled with the parameter as it is listed."""
        measurement = cast("GenericMeasurement", obj)
        return {
            "figures": [
                Figure(
                    str(measurement.parameter),
                    format_with_error(measurement.value, measurement.error),
                ),
                Figure("Method", str(measurement.method)),
            ]
        }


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
    autocomplete_fields = ["sample"]
    list_display = ["measurement_date", "method"]
    # Pairs side by side (#409).
    fields = ("sample", ("measurement_date", "method"), "notes")
    inlines = [MicroXRFElementInline]

    def get_queryset(self, request: AuthenticatedHttpRequest) -> QuerySet:
        """Return queryset with method pre-fetched."""
        return super().get_queryset(request).select_related("method")

    def measurement_summary(self, obj: Model) -> dict[str, Any]:
        """Date, method and number of element maps."""
        measurement = cast("MicroXRFMeasurement", obj)
        return {
            "figures": [
                Figure(
                    "Measured on",
                    date_format(measurement.measurement_date)
                    if measurement.measurement_date
                    else "—",
                ),
                Figure("Method", str(measurement.method or "—")),
                Figure(
                    "Element maps",
                    format_number(
                        MicroXRFElementMap.objects.filter(
                            measurement=measurement
                        ).count()
                    ),
                ),
            ]
        }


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
