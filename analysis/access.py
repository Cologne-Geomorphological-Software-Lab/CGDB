"""Access to raw measurements through orders (#363).

A raw measurement can hold several samples. The assignees of an open order
see one only if all of its samples are samples of their open orders, so
that no sample outside their orders shows up with it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db.models import Count, F, Q

from prototype.access import order_sample_ids, scope_to_accessible_projects

from .models import RawMeasurement

if TYPE_CHECKING:
    from django.db.models import QuerySet


def order_raw_measurements(user: object) -> QuerySet[RawMeasurement]:
    """Return the raw measurements whose samples all are order samples of *user*."""
    ids = order_sample_ids(user)
    return RawMeasurement.objects.annotate(
        total=Count("sample", distinct=True),
        in_orders=Count("sample", filter=Q(sample__in=ids), distinct=True),
    ).filter(in_orders__gt=0, in_orders=F("total"))


def visible_raw_measurements(
    user: object, queryset: QuerySet[RawMeasurement]
) -> QuerySet[RawMeasurement]:
    """Restrict *queryset* to the raw measurements *user* may view."""
    by_project = scope_to_accessible_projects(user, queryset, "project_id")
    if by_project is queryset:
        return queryset
    return queryset.filter(
        Q(pk__in=by_project.values("pk"))
        | Q(pk__in=order_raw_measurements(user).values("pk"))
    )
