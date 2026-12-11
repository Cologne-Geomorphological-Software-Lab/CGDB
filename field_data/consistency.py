"""Consistency of a sample's location, layer, parent sample and project.

Sample.clean() enforces the rules on every save (issue #357). This module
holds what clean() cannot do on its own:

- find_violations() finds rows that break the rules anyway, because they
  predate the rules or were written by a bulk update that skips clean().
  The integrity check job and the list_inconsistent_samples command use it.
- move_sample_with_subsamples() moves a sample and all its subsamples to
  another location in one transaction, which clean() refuses one by one.

Rule numbers follow issue #357. K2 and K6 (core sections) and K7 (depth
within the layer) are not implemented yet.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from django.db import transaction
from django.db.models import F, Q

from .models import Sample

if TYPE_CHECKING:
    from collections.abc import Iterator

    from .models import Layer, Location


class Violation(NamedTuple):
    """One sample that breaks one rule."""

    rule: str
    sample_id: int
    identifier: str
    description: str


def find_violations() -> Iterator[Violation]:
    """Yield every stored sample that breaks K1, K3, K4 or K5."""
    yield from _layer_violations()
    yield from _parent_violations()
    yield from _cycle_violations()


def _layer_violations() -> Iterator[Violation]:
    """K1: the layer belongs to another location."""
    rows = (
        Sample.objects.filter(layer__isnull=False, location__isnull=False)
        .exclude(layer__location_id=F("location_id"))
        .values_list(
            "pk",
            "identifier",
            "location__identifier",
            "layer__identifier",
            "layer__location__identifier",
        )
        .order_by("pk")
    )
    for pk, identifier, location, layer, layer_location in rows.iterator():
        yield Violation(
            "K1",
            pk,
            identifier,
            f"Sample '{identifier}' (id={pk}) is at location '{location}'"
            f" but its layer {layer} belongs to location"
            f" '{layer_location}'.",
        )


def _parent_violations() -> Iterator[Violation]:
    """K3 and K4: a subsample differs from its parent."""
    checks = (
        ("K3", "location"),
        ("K3", "project"),
        ("K4", "layer"),
    )
    for rule, field in checks:
        rows = (
            Sample.objects.filter(
                Q(**{f"{field}__isnull": False})
                & Q(**{f"parent__{field}__isnull": False})
            )
            .exclude(**{f"{field}_id": F(f"parent__{field}_id")})
            .values_list("pk", "identifier", "parent__identifier")
            .order_by("pk")
        )
        for pk, identifier, parent in rows.iterator():
            yield Violation(
                rule,
                pk,
                identifier,
                f"Sample '{identifier}' (id={pk}) has a different {field}"
                f" than its parent sample '{parent}'.",
            )


def _cycle_violations() -> Iterator[Violation]:
    """K5: samples whose chain of parents runs in a circle.

    Loads (id, parent_id) of every subsample once and walks the chains in
    memory: one query instead of one per ancestor.
    """
    parent_of: dict[int, int] = dict(
        Sample.objects.filter(parent__isnull=False).values_list(
            "pk", "parent_id"
        )
    )
    in_cycle: set[int] = set()
    done: set[int] = set()
    for start in parent_of:
        path: list[int] = []
        on_path: set[int] = set()
        current: int | None = start
        while current is not None and current not in done:
            if current in on_path:
                in_cycle.update(path[path.index(current) :])
                break
            path.append(current)
            on_path.add(current)
            current = parent_of.get(current)
        done.update(path)
    if not in_cycle:
        return
    identifiers = dict(
        Sample.objects.filter(pk__in=in_cycle).values_list("pk", "identifier")
    )
    for pk in sorted(in_cycle):
        identifier = identifiers[pk]
        yield Violation(
            "K5",
            pk,
            identifier,
            f"Sample '{identifier}' (id={pk}) is its own ancestor: its"
            " parent samples form a cycle.",
        )


def move_sample_with_subsamples(
    sample: Sample, location: Location, layer: Layer | None
) -> int:
    """Move *sample* and all its subsamples to *location* and *layer*.

    Every sample is saved, so clean() still checks each one against its
    parent and the new location. Every sample in the tree gets *layer*:
    a subsample's layer is its parent's or empty (K4), and save() fills an
    empty one from the parent anyway. Returns the number of samples
    moved. Raises ValidationError, and changes nothing, if any sample in
    the tree fails validation.
    """
    moved = 0
    with transaction.atomic():
        pending: list[tuple[Sample, Sample | None]] = [(sample, None)]
        while pending:
            current, parent = pending.pop()
            current.location = location
            current.layer = layer
            if parent is not None:
                # The in-memory parent already carries the new location, so
                # the subsample is checked against it and not the old row.
                current.parent = parent
            current._moving_subtree = True
            try:
                current.save()
            finally:
                current._moving_subtree = False
            moved += 1
            pending.extend(
                (child, current)
                for child in Sample.objects.filter(parent_id=current.pk)
            )
    return moved
