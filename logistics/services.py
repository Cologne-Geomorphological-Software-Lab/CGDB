"""Recording custody events (#360).

record_custody_event() is the only writer of Sample.current_storage,
Sample.custody_status, the same fields on CoreSection, and of a
container's parent once it has events. It writes the event and recomputes
the state in one transaction. There are no signals, so the admin, imports
and tests all take this path.

Permissions are the caller's business: whoever may change a sample or core
section may record an event for it, and whoever may change storage
locations may record one for a container.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .choices import FINAL_STATUSES
from .models import CustodyEvent, Order, OrderItem, StorageLocation

if TYPE_CHECKING:
    from datetime import datetime

    from django.db.models import Model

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
) -> CustodyEvent:
    """Write a custody event and bring the subject's state up to date.

    Exactly one of *sample*, *core_section* and *container* is given. The
    state afterwards follows the event with the latest `at` (ties broken
    by id), which need not be the new one when it is backdated.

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
    )
    with transaction.atomic():
        event.full_clean()
        subject = _lock_subject(event)
        _check_after_final(event, subject)
        event.save()
        _apply_latest(event, subject)
    return event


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
    """
    # The new event is saved, so there is a latest one.
    latest = cast("CustodyEvent", _latest_event(event, subject))
    if isinstance(subject, StorageLocation):
        subject.parent = latest.to_storage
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
