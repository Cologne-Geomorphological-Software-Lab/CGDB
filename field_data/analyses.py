"""Which analyses exist for a sample, computed in the sample query.

The sample changelist shows one short label per analysis type that a
sample has, and marks types whose rows lack raw data (#361).
annotate_analyses() adds one Exists() subquery per type, so the list costs
one query however many samples it shows. analysis_counts() gives the
counts of one sample for the summary card on its page (#219).

The analysis models are looked up through the app registry: analysis
imports field_data.models, so importing analysis.models here at module
level would be circular for anything field_data loads early.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from django.apps import apps
from django.db.models import Count, Exists, OuterRef, Q, Subquery
from django.db.models.functions import Coalesce
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.html import format_html_join

if TYPE_CHECKING:
    from django.db.models import Model, QuerySet
    from django.utils.safestring import SafeString

    from .models import Sample


class AnalysisType(NamedTuple):
    """One kind of analysis that refers to a sample."""

    key: str
    model: str
    label: str
    name: str


ANALYSIS_TYPES = (
    AnalysisType("grainsize", "analysis.GrainSize", "GS", "Grain size"),
    AnalysisType(
        "luminescence", "analysis.LuminescenceDating", "OSL", "Luminescence"
    ),
    AnalysisType(
        "radiocarbon", "analysis.RadiocarbonDating", "14C", "Radiocarbon"
    ),
    AnalysisType(
        "cosmogenic",
        "analysis.CosmogenicNuclideDating",
        "CN",
        "Cosmogenic nuclides",
    ),
    AnalysisType(
        "microxrf", "analysis.MicroXRFMeasurement", "XRF", "Micro-XRF"
    ),
    AnalysisType("counting", "analysis.Counting", "POL", "Pollen counting"),
    AnalysisType(
        "generic", "analysis.GenericMeasurement", "GEN", "Generic measurement"
    ),
)


def _model(analysis: AnalysisType) -> type[Model]:
    return apps.get_model(analysis.model)


def has_raw_data_field(analysis: AnalysisType) -> bool:
    """Whether rows of this type can point to raw data."""
    return any(
        field.name == "raw_data" for field in _model(analysis)._meta.fields
    )


def annotate_analyses(queryset: QuerySet[Sample]) -> QuerySet[Sample]:
    """Add has_<key> and, where it applies, no_raw_<key> to each sample.

    no_raw_<key> is True when at least one row of that type has no raw
    data.
    """
    annotations = {}
    for analysis in ANALYSIS_TYPES:
        rows = _model(analysis)._default_manager.filter(sample=OuterRef("pk"))
        annotations[f"has_{analysis.key}"] = Exists(rows)
        if has_raw_data_field(analysis):
            annotations[f"no_raw_{analysis.key}"] = Exists(
                rows.filter(raw_data__isnull=True)
            )
    return queryset.annotate(**annotations)


def analyses_of(sample: Sample) -> list[tuple[AnalysisType, bool]]:
    """The analysis types a sample has, each with "raw data missing".

    Reads the annotations of annotate_analyses(); a sample loaded without
    them shows no analyses.
    """
    return [
        (analysis, bool(getattr(sample, f"no_raw_{analysis.key}", False)))
        for analysis in ANALYSIS_TYPES
        if getattr(sample, f"has_{analysis.key}", False)
    ]


def analysis_labels(
    sample_pk: int, present: list[tuple[AnalysisType, bool]]
) -> SafeString | str:
    """One label per analysis type, a warning where raw data are missing.

    Each label opens the sample's tab of that type (#219). *present* comes
    from analyses_of(); "-" when it is empty.
    """
    if not present:
        return "-"
    return format_html_join(
        " ",
        "{}",
        (
            (
                render_to_string(
                    "unfold/helpers/label.html",
                    {
                        "text": analysis.label,
                        "href": reverse(
                            "admin:field_data_sample_"
                            f"{_model(analysis)._meta.model_name}",
                            args=[sample_pk],
                        ),
                        "size": "md",
                        "class": "cgdb-warning-chip" if raw_missing else "",
                        "label_title": (
                            f"{analysis.name}, raw data missing"
                            if raw_missing
                            else analysis.name
                        ),
                    },
                ),
            )
            for analysis, raw_missing in present
        ),
    )


def without_analyses() -> Q:
    """Filter for annotated samples that have no analysis at all."""
    query = Q()
    for analysis in ANALYSIS_TYPES:
        query &= Q(**{f"has_{analysis.key}": False})
    return query


def with_raw_data_missing() -> Q:
    """Filter for annotated samples with an analysis that lacks raw data."""
    query = Q()
    for analysis in ANALYSIS_TYPES:
        if has_raw_data_field(analysis):
            query |= Q(**{f"no_raw_{analysis.key}": True})
    return query


def analysis_counts(sample_pk: int) -> list[tuple[AnalysisType, int, bool]]:
    """Each analysis type with its number of rows for one sample.

    The bool is True when at least one of those rows has no raw data. One
    query: a counting subquery per type on the sample's row.
    """
    from .models import Sample

    annotations: dict[str, Coalesce | Exists] = {}
    for analysis in ANALYSIS_TYPES:
        rows = _model(analysis)._default_manager.filter(sample=OuterRef("pk"))
        annotations[f"n_{analysis.key}"] = Coalesce(
            Subquery(
                rows.order_by()
                .values("sample")
                .annotate(n=Count("pk"))
                .values("n")
            ),
            0,
        )
        if has_raw_data_field(analysis):
            annotations[f"no_raw_{analysis.key}"] = Exists(
                rows.filter(raw_data__isnull=True)
            )
    row = (
        Sample.objects.filter(pk=sample_pk)
        .annotate(**annotations)
        .values(*annotations)
        .get()
    )
    return [
        (
            analysis,
            row[f"n_{analysis.key}"],
            bool(row.get(f"no_raw_{analysis.key}", False)),
        )
        for analysis in ANALYSIS_TYPES
    ]
