"""django-import-export resource classes for the analysis app."""

from __future__ import annotations

from typing import Any

from django.core.exceptions import NON_FIELD_ERRORS
from import_export import fields, resources
from import_export.widgets import JSONWidget

from logistics.lab_results import OrderMatchResourceMixin
from prototype.imports import (
    ColumnCheckResourceMixin,
    LookupWidget,
    SampleWidget,
)
from prototype.mixins import ProjectScopedResourceMixin
from prototype.models import Organisation

from .limits import fraction_sum_problem
from .models import (
    GRAIN_SIZE_INPUT_FIELDS,
    GRAIN_SIZE_STATS_FIELDS,
    CosmogenicNuclideDating,
    GrainSize,
    LuminescenceDating,
    RadiocarbonDating,
    RawMeasurement,
)


class LuminescenceDatingResource(
    ColumnCheckResourceMixin,
    ProjectScopedResourceMixin,
    resources.ModelResource,
):
    """Import/export resource for LuminescenceDating."""

    project_path = "sample__project"
    extra_columns = ("project",)

    sample = fields.Field(
        column_name="sample",
        attribute="sample",
        widget=SampleWidget(),
    )
    # Export only: tells apart samples with the same identifier on re-import.
    project = fields.Field(
        column_name="project",
        attribute="sample__project__label",
        readonly=True,
    )

    class Meta:
        """Resource metadata."""

        model = LuminescenceDating
        fields = (
            "id",
            "sample",
            "project",
            "laboratory_id",
            "sample_id_cll",
            "mineral",
            "dating_approach",
            "signal",
            "protocol",
            "luminescence_age",
            "age_error",
            "palaeodose_value",
            "palaeodose_error",
            "dose_rate",
            "dose_rate_error",
            "age_model",
            "grain_size_min",
            "grain_size_max",
            "aliquot_size",
            "aliquot_number_used_for_palaeodose",
            "od_percent",
            "od_percent_error",
            "od_gy",
            "od_gy_error",
            "beta_source_calibration",
            "instrumental_beta_source_error",
            "uncertainty_beta_source_calibration",
            "fading_correction",
            "g_value",
            "g_value_error",
            "Lnat_Lsat_ratio",
            "dose_rate_measurement_technique",
            "dose_rate_calculation_software",
            "u_ppm",
            "u_ppm_error",
            "th_ppm",
            "th_ppm_error",
            "k_percent",
            "k_percent_error",
            "water_content_for_dating",
            "water_content_for_dating_error",
            "a_value",
            "a_value_error",
            "alpha_dose_rate",
            "alpha_dose_rate_error",
            "beta_dose_rate",
            "beta_dose_rate_error",
            "gamma_dose_rate",
            "gamma_dose_rate_error",
            "cosmic_dose_rate",
            "cosmic_dose_rate_error",
            "published",
            "year_of_publication",
            "thesis",
            "comments",
            "data_quality",
            "quality_note",
        )
        export_order = (
            "id",
            "sample",
            "laboratory_id",
            "sample_id_cll",
            "mineral",
            "dating_approach",
            "signal",
            "protocol",
            "luminescence_age",
            "age_error",
            "palaeodose_value",
            "palaeodose_error",
            "dose_rate",
            "dose_rate_error",
            "age_model",
            "grain_size_min",
            "grain_size_max",
            "aliquot_size",
            "aliquot_number_used_for_palaeodose",
            "od_percent",
            "od_percent_error",
            "od_gy",
            "od_gy_error",
            "beta_source_calibration",
            "instrumental_beta_source_error",
            "uncertainty_beta_source_calibration",
            "fading_correction",
            "g_value",
            "g_value_error",
            "Lnat_Lsat_ratio",
            "dose_rate_measurement_technique",
            "dose_rate_calculation_software",
            "u_ppm",
            "u_ppm_error",
            "th_ppm",
            "th_ppm_error",
            "k_percent",
            "k_percent_error",
            "water_content_for_dating",
            "water_content_for_dating_error",
            "a_value",
            "a_value_error",
            "alpha_dose_rate",
            "alpha_dose_rate_error",
            "beta_dose_rate",
            "beta_dose_rate_error",
            "gamma_dose_rate",
            "gamma_dose_rate_error",
            "cosmic_dose_rate",
            "cosmic_dose_rate_error",
            "published",
            "year_of_publication",
            "thesis",
            "comments",
            "data_quality",
            "quality_note",
        )


class RadiocarbonDatingResource(
    OrderMatchResourceMixin,
    ColumnCheckResourceMixin,
    ProjectScopedResourceMixin,
    resources.ModelResource,
):
    """Import/export resource for RadiocarbonDating.

    With an order, rows are matched to samples by their lab number (#365).
    """

    project_path = "sample__project"
    extra_columns = ("project",)

    sample = fields.Field(
        column_name="sample",
        attribute="sample",
        widget=SampleWidget(),
    )
    # Export only: tells apart samples with the same identifier on re-import.
    project = fields.Field(
        column_name="project",
        attribute="sample__project__label",
        readonly=True,
    )
    lab = fields.Field(
        column_name="lab",
        attribute="organisation",
        widget=LookupWidget(Organisation, field="name"),
    )

    class Meta:
        """Resource metadata."""

        model = RadiocarbonDating
        fields = (
            "id",
            "sample",
            "project",
            "lab",
            "lab_id",
            "age",
            "age_error",
            "data_quality",
            "quality_note",
        )
        export_order = (
            "id",
            "sample",
            "project",
            "lab",
            "lab_id",
            "age",
            "age_error",
            "data_quality",
            "quality_note",
        )


class CosmogenicNuclideDatingResource(resources.ModelResource):
    """Export resource for CosmogenicNuclideDating.

    `lab` is the lab's name, empty if unknown (#463).
    """

    lab = fields.Field(
        column_name="lab",
        attribute="organisation",
        widget=LookupWidget(Organisation, field="name"),
    )

    class Meta:
        """Resource metadata."""

        model = CosmogenicNuclideDating
        exclude = ("organisation",)


class GrainSizeResource(
    ColumnCheckResourceMixin,
    ProjectScopedResourceMixin,
    resources.ModelResource,
):
    """Import/export resource for GrainSize.

    tech debt A7: originally omitted raw_data/classes/measured_data, so a
    CSV-imported record lost the provenance the single-record admin upload
    path (GrainSizeAdmin.process_file) captures. `source` is deliberately
    NOT a CSV column - it's an editable=False, system-managed field on the
    model (see GrainSize.source), so before_save_instance() forces it to
    "file" for every imported row instead of trusting a CSV column.
    """

    project_path = "sample__project"
    extra_columns = ("project",)

    sample = fields.Field(
        column_name="sample",
        attribute="sample",
        widget=SampleWidget(),
    )
    # Export only: tells apart samples with the same identifier on re-import.
    project = fields.Field(
        column_name="project",
        attribute="sample__project__label",
        readonly=True,
    )
    raw_data = fields.Field(
        column_name="raw_data",
        attribute="raw_data",
        widget=LookupWidget(RawMeasurement, field="pk"),
    )
    classes = fields.Field(
        column_name="classes",
        attribute="classes",
        widget=JSONWidget(),
    )
    measured_data = fields.Field(
        column_name="measured_data",
        attribute="measured_data",
        widget=JSONWidget(),
    )

    class Meta:
        """Resource metadata."""

        model = GrainSize
        fields = (
            "id",
            "sample",
            "project",
            # GRAIN_SIZE_INPUT_FIELDS starts with "sample", placed above.
            *GRAIN_SIZE_INPUT_FIELDS[1:],
            *GRAIN_SIZE_STATS_FIELDS,
        )
        export_order = fields
        # Runs GrainSize.clean() per imported row, so a distribution that
        # the admin form would reject is reported in the import preview
        # instead of being saved with truncated fractions (#282).
        clean_model_instances = True

    def validate_instance(
        self,
        instance: GrainSize,
        import_validation_errors: dict[str, Any] | None = None,
        validate_unique: bool = True,  # noqa: FBT002  # import-export's signature
    ) -> None:
        """Also reject a row whose fractions, given without measured data, miss 100 % (#417).

        With measured data, GrainSize.save() computes the fractions itself
        (classes always have a default). The form shows the fractions
        read-only, so the check lives here and not in clean().
        """
        errors = dict(import_validation_errors or {})
        problem = (
            None if instance.measured_data else fraction_sum_problem(instance)
        )
        if problem:
            errors[NON_FIELD_ERRORS] = [problem]
        super().validate_instance(instance, errors, validate_unique)

    def before_save_instance(
        self,
        instance: GrainSize,
        row: dict[str, Any],
        **kwargs: object,
    ) -> None:
        """Mark every CSV-imported row as file-sourced, like the admin upload path."""
        instance.source = "file"
        super().before_save_instance(instance, row, **kwargs)
