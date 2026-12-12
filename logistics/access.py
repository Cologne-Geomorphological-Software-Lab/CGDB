"""Who may see and manage orders (#362).

Orders are not project data: one order can hold samples of several
projects. The rules follow from the samples and, for service orders, from
the service project:

- An internal handover or an outgoing order is managed by whoever may
  change the projects of all its samples.
- An incoming service order is managed by members of its service project
  with the role "Principal Investigator".
- An order is visible to whoever may view a project of its samples or its
  service project, and to its responsible person, assignees and creator.

Access for assignees to the samples themselves is in prototype.access
(order_samples, has_order_access, #363).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db.models import Q

from field_data.models import Sample
from prototype.access import (
    accessible_projects,
    has_model_perm,
    has_project_perm,
    is_principal_investigator_of,
    is_superuser,
)

from .models import Order

if TYPE_CHECKING:
    from collections.abc import Iterable

    from django.db.models import QuerySet

    from prototype.models import Project


def sample_project(sample: Sample) -> Project | None:
    """The project a sample belongs to, directly or through its location."""
    if sample.project is not None:
        return sample.project
    location = sample.location
    return location.project if location is not None else None


def visible_orders(user: object, queryset: QuerySet[Order]) -> QuerySet[Order]:
    """Restrict *queryset* to the orders *user* may see."""
    if is_superuser(user):
        return queryset
    project_ids = accessible_projects(user).values_list("id", flat=True)
    user_pk = getattr(user, "pk", None)
    visible = queryset.filter(
        Q(items__sample__project_id__in=project_ids)
        | Q(items__sample__location__project_id__in=project_ids)
        | Q(project_id__in=project_ids)
        | Q(responsible__user_id=user_pk)
        | Q(assignees__user_id=user_pk)
        | Q(created_by_id=user_pk)
    )
    return queryset.filter(pk__in=visible.values("pk"))


def may_add_sample(user: object, order: Order, sample: Sample) -> bool:
    """Whether *user* may put *sample* into *order*."""
    if is_superuser(user):
        return True
    project = sample_project(sample)
    if project is None:
        return False
    if order.direction == Order.INCOMING_SERVICE:
        return (
            order.project is not None
            and project == order.project
            and is_principal_investigator_of(user, project)
        )
    return has_project_perm(user, "change", project)


def can_manage_order(user: object, order: Order) -> bool:
    """Whether *user* may change *order* and its items."""
    if is_superuser(user):
        return True
    if not has_model_perm(user, "change", Order):
        return False
    if order.direction == Order.INCOMING_SERVICE:
        return order.project is not None and is_principal_investigator_of(
            user, order.project
        )
    samples = _samples_of(order)
    if not samples:
        user_pk = getattr(user, "pk", None)
        return user_pk is not None and user_pk in {
            order.created_by_id,  # pyright: ignore[reportAttributeAccessIssue]  # FK *_id attribute, no django-stubs plugin in basedpyright
            order.responsible.user_id if order.responsible_id else None,  # pyright: ignore[reportAttributeAccessIssue]  # see above
        }
    return all(may_add_sample(user, order, sample) for sample in samples)


def _samples_of(order: Order) -> Iterable[Sample]:
    if order.pk is None:
        return []
    return list(
        Sample.objects.filter(order_items__order=order).select_related(
            "project", "location__project"
        )
    )
