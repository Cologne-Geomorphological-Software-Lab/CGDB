"""Recording custody events (#360).

record_custody_event() is the only writer of Sample.current_storage,
Sample.custody_status, the same fields on CoreSection, and of a
container's parent once it has events. It writes the event and recomputes
the state in one transaction. There are no signals, so the admin, imports
and tests all take this path. An event for a container is repeated for
what was in it at the time (#408).

Permissions are the caller's business: whoever may change a sample or core
section may record an event for it, and whoever may change storage
locations may record one for a container. The events repeated for a
container's contents need no further permission.
"""

from __future__ import annotations

import dataclasses
import functools
from typing import TYPE_CHECKING, cast

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Exists, OuterRef, Q, Subquery
from django.db.models.lookups import Exact
from django.utils import timezone

from prototype.access import sync_member_permissions
from prototype.models import Project

from . import choices
from .choices import FINAL_STATUSES
from .models import CustodyEvent, Order, OrderItem, StorageLocation

if TYPE_CHECKING:
    from collections.abc import Iterable
    from datetime import datetime

    from django.db.models import Model, QuerySet

    from field_data.models import CoreSection, Sample
    from prototype.models import Organisation, Researcher


def record_custody_event(  # noqa: PLR0913  # one keyword per event field
    *,
    kind: str,
    sample: Sample | None = None,
    core_section: CoreSection | None = None,
    container: StorageLocation | None = None,
    to_storage: StorageLocation | None = None,
    organisation: Organisation | None = None,
    at: datetime | None = None,
    by: Researcher | None = None,
    note: str = "",
    order_item: OrderItem | None = None,
    via: CustodyEvent | None = None,
) -> CustodyEvent:
    """Write a custody event and bring the subject's state up to date.

    Exactly one of *sample*, *core_section* and *container* is given. The
    state afterwards follows the event with the latest `at` (ties broken
    by id), which need not be the new one when it is backdated. An event
    for a container is repeated for its contents, see
    _follow_into_contents().

    Raises:
        ValidationError: The event is incomplete, or the subject was
            consumed, disposed or split and *note* gives no reason.
    """
    event = CustodyEvent(
        kind=kind,
        sample=sample,
        core_section=core_section,
        container=container,
        to_storage=to_storage,
        organisation=organisation,
        at=at or timezone.now(),
        by=by,
        note=note,
        order_item=order_item,
        via=via,
    )
    with transaction.atomic():
        event.full_clean()
        subject = _lock_subject(event)
        _check_after_final(event, subject)
        event.save()
        _apply_latest(event, subject)
        if event.container is not None:
            _follow_into_contents(event, event.container)
    return event


def _follow_into_contents(
    event: CustodyEvent, container: StorageLocation
) -> None:
    """Repeat the container's *event* for what was in it at the time (#408).

    Each object in the container gets an event of the same kind,
    organisation and time that names the container as its place and links
    to *event* through `via`. An object's own place is unchanged when a
    later event of its own moved it elsewhere. Objects consumed, disposed
    or split are left out. An event repeated for a container inside
    repeats itself for that container's contents in turn.
    """
    from field_data.models import CoreSection, Sample

    repeat = functools.partial(
        record_custody_event,
        kind=event.kind,
        organisation=event.organisation,
        at=event.at,
        by=event.by,
        to_storage=container,
        via=event,
    )
    for sample in _inside(Sample.objects.all(), "sample", container, event.at):
        repeat(sample=sample)
    for section in _inside(
        CoreSection.objects.all(), "core_section", container, event.at
    ):
        repeat(core_section=section)
    inner = _inside(
        StorageLocation.objects.all(), "container", container, event.at
    )
    never_placed = StorageLocation.objects.filter(parent=container).exclude(
        Exists(CustodyEvent.objects.filter(container=OuterRef("pk")))
    )
    for child in (inner | never_placed).exclude(
        custody_status__in=FINAL_STATUSES
    ):
        repeat(container=child)


def _inside[M: Model](
    objects: QuerySet[M],
    subject_field: str,
    container: StorageLocation,
    at: datetime,
) -> QuerySet[M]:
    """Objects whose latest event at or before *at* put them in *container*.

    A container that never had an event is not found here: its place is
    the parent it was given, see _follow_into_contents().
    """
    place = (
        CustodyEvent.objects.filter(
            Q(**{subject_field: OuterRef("pk")}), at__lte=at
        )
        .order_by("-at", "-id")
        .values("to_storage")[:1]
    )
    return (
        objects.filter(Exact(Subquery(place), container.pk))
        .exclude(custody_status__in=FINAL_STATUSES)
        .order_by("pk")
    )


def _subject_field(event: CustodyEvent) -> str:
    """Name of the field that holds the event's subject."""
    if event.sample is not None:
        return "sample"
    if event.core_section is not None:
        return "core_section"
    return "container"


def _lock_subject(event: CustodyEvent) -> Model:
    """Lock the subject's row so two events do not interleave."""
    # full_clean() has checked that there is exactly one subject.
    subject = cast("Model", event.subject)
    type(subject).objects.select_for_update().filter(pk=subject.pk).first()  # type: ignore[attr-defined]
    return subject


def _latest_event(event: CustodyEvent, subject: Model) -> CustodyEvent | None:
    """The subject's event with the latest `at`, ties broken by id."""
    return (
        CustodyEvent.objects.filter(**{_subject_field(event): subject})
        .order_by("-at", "-id")
        .first()
    )


def _check_after_final(event: CustodyEvent, subject: Model) -> None:
    """After consumed, disposed or split, an event needs a reason."""
    latest = _latest_event(event, subject)
    if (
        latest is not None
        and latest.status_after in FINAL_STATUSES
        and not event.note.strip()
    ):
        raise ValidationError(
            {
                "note": (
                    f"{subject} was {latest.get_kind_display().lower()}"  # pyright: ignore[reportAttributeAccessIssue]  # Django-generated choices-field accessor
                    f" on {latest.at:%Y-%m-%d}. Give the reason for a"
                    " further event in the note."
                )
            }
        )


def _apply_latest(event: CustodyEvent, subject: Model) -> None:
    """Set the subject's state from its latest event.

    Samples and core sections are updated with QuerySet.update(): the
    event is validated, and the subject's own rules (layer, project,
    subsamples) are not this function's business. A container is saved
    with full validation, so it cannot end up inside itself.

    A container keeps the last place it was in when its latest event has
    none, such as "shipped", so its path still says where it came from
    (#408).
    """
    # The new event is saved, so there is a latest one.
    latest = cast("CustodyEvent", _latest_event(event, subject))
    if isinstance(subject, StorageLocation):
        last_place = (
            CustodyEvent.objects.filter(
                container=subject, to_storage__isnull=False
            )
            .order_by("-at", "-id")
            .first()
        )
        if last_place is not None:
            subject.parent = last_place.to_storage
        subject.custody_status = latest.status_after
        try:
            subject.save()
        except ValidationError as exc:
            raise ValidationError({"to_storage": exc.messages}) from exc
        return
    state = {
        "current_storage": latest.to_storage,
        "custody_status": latest.status_after,
    }
    type(subject).objects.filter(pk=subject.pk).update(**state)  # type: ignore[attr-defined]
    for field, value in state.items():
        setattr(subject, field, value)


def create_service_project(order: Order) -> Project:
    """Create the service project of the incoming service order *order*.

    One project per order keeps the client's identifiers as they are: a
    client who sends "S1" again in a later order would collide with the
    first one in a shared project (#364). The head of the order's lab
    leads the project; the head and the responsible person become members
    if they have a login. The project is never public and belongs to no
    research group.
    """
    client = order.requested_by
    title = f"Service {order.reference}"
    if client is not None:
        title += f", {client}"
        if client.organisation is not None:
            title += f" ({client.organisation})"
    head = order.lab.head_of_group if order.lab is not None else None
    with transaction.atomic():
        project = Project.objects.create(
            title=title[:200],
            label=order.reference,
            kind=Project.SERVICE,
            public=False,
        )
        if head is not None:
            project.principal_investigator.add(head)
        users = [
            person.user
            for person in (head, order.responsible)
            if person is not None and person.user is not None
        ]
        project.members.add(*users)
        sync_member_permissions(project)
    return project


# Sample.identifier holds at most this many characters.
_MAX_IDENTIFIER = 40


@dataclasses.dataclass
class Received:
    """What receive_samples() did with a list of identifiers."""

    created: list[Sample] = dataclasses.field(default_factory=list)
    existing: list[str] = dataclasses.field(default_factory=list)
    too_long: list[str] = dataclasses.field(default_factory=list)


def receive_samples(
    order: Order,
    identifiers: Iterable[str],
    to_storage: StorageLocation,
    by: Researcher | None = None,
) -> Received:
    """Create the samples a client sent for the service order *order*.

    Each identifier becomes a sample of the order's service project,
    unchanged, an item of the order with the identifier as external
    number, and a "received" custody event naming the client's
    organisation (#364). Blank lines and repeats are ignored; identifiers
    the project already has, or that are too long, are reported instead.
    """
    from field_data.models import Sample

    if order.project is None:
        msg = "The order has no service project."
        raise ValidationError(msg)
    wanted = list(dict.fromkeys(i.strip() for i in identifiers if i.strip()))
    result = Received(
        too_long=[i for i in wanted if len(i) > _MAX_IDENTIFIER],
        existing=sorted(
            Sample.objects.filter(
                project=order.project, identifier__in=wanted
            ).values_list("identifier", flat=True)
        ),
    )
    skipped = {*result.too_long, *result.existing}
    with transaction.atomic():
        for identifier in wanted:
            if identifier in skipped:
                continue
            sample = Sample.objects.create(
                identifier=identifier, project=order.project
            )
            item = OrderItem.objects.create(
                order=order, sample=sample, external_id=identifier
            )
            record_custody_event(
                kind=CustodyEvent.RECEIVED,
                sample=sample,
                to_storage=to_storage,
                organisation=order.organisation,
                by=by,
                order_item=item,
            )
            result.created.append(sample)
    return result


# Samples that cannot go back to the client any more.
_NOT_RETURNABLE = frozenset({*FINAL_STATUSES, choices.RETURNED_TO_OWNER})


def return_samples(order: Order, by: Researcher | None = None) -> int:
    """Record that the samples of *order* went back to the client.

    Writes "returned to owner" with the order's organisation for every
    sample not yet returned, consumed, disposed or split. Returns how many.
    """
    items = order.items.select_related("sample").exclude(  # pyright: ignore[reportAttributeAccessIssue]  # reverse FK related_name accessor
        sample__custody_status__in=_NOT_RETURNABLE
    )
    count = 0
    with transaction.atomic():
        for item in items:
            record_custody_event(
                kind=CustodyEvent.RETURNED_TO_OWNER,
                sample=item.sample,
                organisation=order.organisation,
                by=by,
                order_item=item,
            )
            count += 1
    return count


def add_subsample_to_orders(user: object, subsample: Sample) -> list[Order]:
    """Put *subsample* into the open orders of its parent that *user* works on.

    An assignee who takes a subsample from an order's sample keeps working
    on it within the same orders (#363). Returns the orders it was added
    to.
    """
    user_pk = getattr(user, "pk", None)
    if subsample.parent is None or user_pk is None:
        return []
    orders = list(
        Order.objects.filter(
            status=Order.OPEN,
            assignees__user_id=user_pk,
            items__sample=subsample.parent,
        ).distinct()
    )
    with transaction.atomic():
        for order in orders:
            OrderItem.objects.create(order=order, sample=subsample)
    return orders
