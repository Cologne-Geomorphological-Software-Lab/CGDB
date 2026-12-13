"""Consistency of a sample's location, layer, core section, parent and project.

Sample.clean() enforces the rules on every save (issue #357). This module
holds what clean() cannot do on its own:

- find_violations() finds rows that break the rules anyway, because they
  predate the rules or were written by a bulk update that skips clean().
  The integrity check job and the list_inconsistent_samples command use it.
- move_sample_with_subsamples() moves a sample and all its subsamples to
  another location in one transaction, which clean() refuses one by one.
- split_core_section() cuts a whole core section into two halves and
  records the custody events for it.

Rule numbers K1 to K8 follow issue #357; K7 (depth within the layer) waits
for a fixed layer depth unit (#237). V1 and V2 check a sample's own values
(#340): the top depth is not below the bottom depth, and the weight is not
negative.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from django.db import transaction
from django.db.models import F, Q

from logistics.models import CustodyEvent
from logistics.services import record_custody_event

from .models import CoreSection, Sample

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
    """Yield every stored sample that breaks K1 to K6, V1 or V2."""
    yield from _layer_violations()
    yield from _core_section_violations()
    yield from _parent_violations()
    yield from _parent_core_section_violations()
    yield from _cycle_violations()
    yield from _depth_violations()
    yield from _value_violations()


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


def _core_section_violations() -> Iterator[Violation]:
    """K2: the core section belongs to another location."""
    rows = (
        Sample.objects.filter(
            core_section__isnull=False, location__isnull=False
        )
        .exclude(core_section__location_id=F("location_id"))
        .values_list("pk", "identifier", "core_section__location__identifier")
        .order_by("pk")
    )
    for pk, identifier, section_location in rows.iterator():
        yield Violation(
            "K2",
            pk,
            identifier,
            f"Sample '{identifier}' (id={pk}) comes from a core section of"
            f" location '{section_location}', not of its own location.",
        )


def _parent_core_section_violations() -> Iterator[Violation]:
    """K4: a subsample's core section is neither the parent's nor its half."""
    rows = (
        Sample.objects.filter(
            core_section__isnull=False, parent__core_section__isnull=False
        )
        .exclude(core_section_id=F("parent__core_section_id"))
        .exclude(core_section__split_from_id=F("parent__core_section_id"))
        .values_list("pk", "identifier", "parent__identifier")
        .order_by("pk")
    )
    for pk, identifier, parent in rows.iterator():
        yield Violation(
            "K4",
            pk,
            identifier,
            f"Sample '{identifier}' (id={pk}) comes from another core"
            f" section than its parent sample '{parent}'.",
        )


def _depth_violations() -> Iterator[Violation]:
    """K6: the sample lies outside its core section's depths."""
    rows = (
        Sample.objects.filter(core_section__isnull=False)
        .filter(
            Q(depth_top__lt=F("core_section__depth_top"))
            | Q(depth_bottom__gt=F("core_section__depth_bottom"))
        )
        .values_list("pk", "identifier")
        .order_by("pk")
    )
    for pk, identifier in rows.iterator():
        yield Violation(
            "K6",
            pk,
            identifier,
            f"Sample '{identifier}' (id={pk}) lies outside the depths of"
            " its core section.",
        )


def _value_violations() -> Iterator[Violation]:
    """V1: the top depth is below the bottom depth; V2: negative weight."""
    inverted = (
        Sample.objects.filter(depth_top__gt=F("depth_bottom"))
        .values_list("pk", "identifier", "depth_top", "depth_bottom")
        .order_by("pk")
    )
    for pk, identifier, top, bottom in inverted.iterator():
        yield Violation(
            "V1",
            pk,
            identifier,
            f"Sample '{identifier}' (id={pk}) has its top depth ({top} cm)"
            f" below its bottom depth ({bottom} cm).",
        )
    negative = (
        Sample.objects.filter(weight__lt=0)
        .values_list("pk", "identifier", "weight")
        .order_by("pk")
    )
    for pk, identifier, weight in negative.iterator():
        yield Violation(
            "V2",
            pk,
            identifier,
            f"Sample '{identifier}' (id={pk}) has a negative weight"
            f" ({weight} g).",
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
    sample: Sample,
    location: Location,
    layer: Layer | None,
    core_section: CoreSection | None = None,
) -> int:
    """Move *sample* and all its subsamples to a new location.

    Every sample is saved, so clean() still checks each one against its
    parent and the new location. Every sample in the tree gets *layer* and
    *core_section*: a subsample's layer and section are its parent's or
    empty (K4), and save() fills empty ones from the parent anyway; a
    subsample that came from a half of the old section comes from the new
    section afterwards. Returns the number of samples moved. Raises ValidationError, and changes nothing, if any sample in
    the tree fails validation.
    """
    moved = 0
    with transaction.atomic():
        pending: list[tuple[Sample, Sample | None]] = [(sample, None)]
        while pending:
            current, parent = pending.pop()
            current.location = location
            current.layer = layer
            current.core_section = core_section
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


def split_core_section(section: CoreSection) -> list[CoreSection]:
    """Create an archive and a working half of the whole *section*.

    The halves copy location, identifier and depths and point back to the
    section, which stays: samples taken before the split refer to it. The
    section gets a "split" custody event; each half a "derived" event to
    the section's storage location, if it had one (#360).
    """
    with transaction.atomic():
        storage = (
            CoreSection.objects.filter(pk=section.pk)
            .select_related("current_storage")
            .get()
            .current_storage
        )
        halves = [
            CoreSection.objects.create(
                location=section.location,
                identifier=section.identifier,
                depth_top=section.depth_top,
                depth_bottom=section.depth_bottom,
                half=half,
                split_from=section,
            )
            for half in (CoreSection.ARCHIVE, CoreSection.WORKING)
        ]
        record_custody_event(core_section=section, kind=CustodyEvent.SPLIT)
        if storage is not None:
            for half in halves:
                record_custody_event(
                    core_section=half,
                    kind=CustodyEvent.DERIVED,
                    to_storage=storage,
                    note=f"Half of {section}.",
                )
        return halves
