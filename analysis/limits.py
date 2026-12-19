"""Stored measurement values that break the limits of their fields (#417).

The limits are the validators PERCENT, NON_NEGATIVE and UNIT_INTERVAL on the
model fields; forms and the table import enforce them on entry. This module
finds older rows that break them, for the integrity check, and holds the
check of the grain size fraction sum, which the table import uses as well.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from django.apps import apps
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db.models import Q

from .models import NON_NEGATIVE, PERCENT, UNIT_INTERVAL, GrainSize

if TYPE_CHECKING:
    from collections.abc import Iterator

    from django.db.models import Field, Model

_LIMITS = (*PERCENT, *NON_NEGATIVE, *UNIT_INTERVAL)

FRACTIONS = (
    "clay",
    "fine_silt",
    "medium_silt",
    "coarse_silt",
    "fine_sand",
    "medium_sand",
    "coarse_sand",
    "gravel",
)
# How far the eight fractions may add up away from 100 %, in percentage
# points, decided with the users (#417): eight shares rounded to 0.1 % are
# at most 0.4 off, the rest leaves room for other rounding in a source.
FRACTION_SUM_TOLERANCE = 1.0


class LimitViolation(NamedTuple):
    """A stored value outside its field's limits."""

    model: str
    pk: int
    description: str


def fraction_sum_problem(analysis: GrainSize) -> str | None:
    """Why the eight fractions do not add up to 100 %, or None.

    Only checked when all eight are given. A record with measured data gets
    its fractions computed on saving, so they add up to 100 % anyway.
    """
    shares = [getattr(analysis, name) for name in FRACTIONS]
    if None in shares:
        return None
    total = sum(shares)
    if abs(total - 100) <= FRACTION_SUM_TOLERANCE:
        return None
    return (
        f"The fractions add up to {total:.1f} %, not 100 ± "
        f"{FRACTION_SUM_TOLERANCE:g} %."
    )


def _limited_fields(
    model: type[Model],
) -> Iterator[tuple[Field, float | None, float | None]]:
    for field in model._meta.concrete_fields:
        limits = [v for v in field.validators if v in _LIMITS]
        if not limits:
            continue
        low = next(
            (
                v.limit_value
                for v in limits
                if isinstance(v, MinValueValidator)
            ),
            None,
        )
        high = next(
            (
                v.limit_value
                for v in limits
                if isinstance(v, MaxValueValidator)
            ),
            None,
        )
        yield field, low, high


def _field_violations(model: type[Model]) -> Iterator[LimitViolation]:
    for field, low, high in _limited_fields(model):
        outside = Q()
        if low is not None:
            outside |= Q(**{f"{field.name}__lt": low})
        if high is not None:
            outside |= Q(**{f"{field.name}__gt": high})
        bounds = f"{low if low is not None else '-∞'}–{high if high is not None else '∞'}"
        rows = (
            model._default_manager.filter(outside)
            .values_list("pk", field.name)
            .order_by("pk")
        )
        for pk, value in rows.iterator():
            yield LimitViolation(
                model._meta.label,
                pk,
                f"{model._meta.verbose_name} id={pk}: {field.verbose_name} is {value}, outside {bounds}.",
            )


def _fraction_sum_violations() -> Iterator[LimitViolation]:
    complete = GrainSize.objects.exclude(
        Q(**{f"{name}__isnull": True for name in FRACTIONS}, _connector=Q.OR)
    ).order_by("pk")
    for analysis in complete.only("pk", *FRACTIONS).iterator():
        problem = fraction_sum_problem(analysis)
        if problem:
            yield LimitViolation(
                GrainSize._meta.label,
                analysis.pk,
                f"grain size analysis id={analysis.pk}: {problem}",
            )


def find_limit_violations() -> Iterator[LimitViolation]:
    """Every stored measurement value outside its limits, then every wrong fraction sum."""
    for model in apps.get_app_config("analysis").get_models():
        yield from _field_violations(model)
    yield from _fraction_sum_violations()
