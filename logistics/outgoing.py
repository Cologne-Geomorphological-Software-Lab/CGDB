"""Outgoing orders: shipping, the lab's numbers and returned material (#365).

Samples sent to an external lab stay visible as "at an external
organisation". The lab assigns its own numbers, which go into the order's
items, so that results keyed by those numbers can be matched to the
samples later.
"""

from __future__ import annotations

import dataclasses
import re
from typing import TYPE_CHECKING

from django.db import transaction

from . import choices
from .models import CustodyEvent, OrderItem
from .services import record_custody_event

if TYPE_CHECKING:
    from collections.abc import Iterable

    from prototype.models import Researcher

    from .models import Order, StorageLocation

# Samples that cannot be shipped (again): already out, gone or split.
_NOT_SHIPPABLE = frozenset(
    {
        *choices.FINAL_STATUSES,
        choices.AT_EXTERNAL,
        choices.RETURNED_TO_OWNER,
    }
)
# A pasted line: sample identifier, then the lab's number, separated by a
# tab (a copied spreadsheet), a semicolon or a comma.
_LINE = re.compile(r"^\s*([^\t;,]+?)\s*[\t;,]\s*(.+?)\s*$")


@dataclasses.dataclass
class Shipped:
    """What ship_samples() did."""

    shipped: int = 0
    skipped: list[str] = dataclasses.field(default_factory=list)


def ship_samples(order: Order, by: Researcher | None = None) -> Shipped:
    """Record that the samples of *order* went to its external lab.

    Writes "shipped" with the order's organisation for each item. Samples
    already at an external organisation, returned, consumed, disposed or
    split are skipped.
    """
    result = Shipped()
    items = OrderItem.objects.filter(order=order).select_related("sample")
    with transaction.atomic():
        for item in items:
            if item.sample.custody_status in _NOT_SHIPPABLE:
                result.skipped.append(str(item.sample))
                continue
            record_custody_event(
                kind=CustodyEvent.SHIPPED,
                sample=item.sample,
                organisation=order.organisation,
                by=by,
                order_item=item,
            )
            result.shipped += 1
    return result


@dataclasses.dataclass
class LabNumbers:
    """What set_lab_numbers() did with a pasted list."""

    updated: int = 0
    unknown: list[str] = dataclasses.field(default_factory=list)
    ambiguous: list[str] = dataclasses.field(default_factory=list)
    malformed: list[str] = dataclasses.field(default_factory=list)


def parse_lab_numbers(text: str) -> tuple[list[tuple[str, str]], list[str]]:
    """Split pasted lines into (identifier, lab number) pairs.

    Returns the pairs and the non-blank lines that have no second column.
    """
    pairs: list[tuple[str, str]] = []
    malformed: list[str] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        match = _LINE.match(line)
        if match is None:
            malformed.append(line.strip())
        else:
            pairs.append((match.group(1), match.group(2)))
    return pairs, malformed


def set_lab_numbers(order: Order, text: str) -> LabNumbers:
    """Store the lab's numbers from a pasted two-column list.

    Each line names a sample of *order* by its identifier and gives the
    lab's number for it. Identifiers that are not in the order, or that
    two samples of the order share, are reported instead of guessed.
    """
    pairs, malformed = parse_lab_numbers(text)
    result = LabNumbers(malformed=malformed)
    by_identifier: dict[str, list[OrderItem]] = {}
    for item in OrderItem.objects.filter(order=order).select_related("sample"):
        by_identifier.setdefault(item.sample.identifier, []).append(item)
    with transaction.atomic():
        for identifier, number in pairs:
            items = by_identifier.get(identifier, [])
            if not items:
                result.unknown.append(identifier)
            elif len(items) > 1:
                result.ambiguous.append(identifier)
            else:
                items[0].external_id = number
                items[0].save()
                result.updated += 1
    return result


def receive_returned(
    order: Order,
    items: Iterable[OrderItem],
    to_storage: StorageLocation,
    by: Researcher | None = None,
) -> int:
    """Record that the material of *items* came back from the lab.

    Writes "received" with the order's organisation and *to_storage* for
    each item. Returns how many.
    """
    count = 0
    with transaction.atomic():
        for item in items:
            record_custody_event(
                kind=CustodyEvent.RECEIVED,
                sample=item.sample,
                to_storage=to_storage,
                organisation=order.organisation,
                by=by,
                order_item=item,
            )
            count += 1
    return count
