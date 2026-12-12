"""Models of the logistics app: where samples and cores are kept.

StorageLocation is a register of places (buildings, rooms, shelves,
freezers) and movable containers (boxes, core trays, bags), nested through
`parent`. It belongs to the institution, not to a project: every user with
a role sees the structure, the "Laboratory" group edits it (#358).

CustodyEvent (#360) records what happened to a sample, a core section or a
container: stored, moved, shipped, consumed. The events are append-only;
logistics.services.record_custody_event() writes them and keeps the
current state of the object in step.
"""

from __future__ import annotations

from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.utils import timezone

from prototype.models import BaseModel

from . import choices

# Letters and digits that are hard to confuse on a handwritten or printed
# label: no 0/O, no 1/I/L.
CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
CODE_MAX_LENGTH = 12

# Separator between the labels of a storage path, e.g. "Shelf C › Box 17".
PATH_SEPARATOR = " › "

validate_code = RegexValidator(
    rf"^[{CODE_ALPHABET}]+$",
    message=(
        "Use upper-case letters and digits only, without 0, O, 1, I and L,"
        " which are easily confused on labels."
    ),
)


class StorageLocation(BaseModel):
    """A place or a container where samples and cores are kept.

    Attributes:
        parent (ForeignKey): The place or container this one is inside of.
            Empty for top-level places such as buildings.
        kind (CharField): What it is. Places (building, room, cabinet,
            shelf, freezer) are fixed; containers (box, core tray, bag) can
            move. A place cannot be inside a container.
        code (CharField): Short unique code for labels, upper-case letters
            and digits without easily confused characters.
        label (CharField): Name shown to people, e.g. "Cold room 2".
        conditions (CharField): Storage conditions, e.g. "light-tight" or
            "4 °C".
        active (BooleanField): Inactive locations are kept for history but
            no longer offered. Deactivate instead of deleting once anything
            has been stored there.
    """

    BUILDING = "building"
    ROOM = "room"
    CABINET = "cabinet"
    SHELF = "shelf"
    FREEZER = "freezer"
    BOX = "box"
    CORE_TRAY = "core_tray"
    BAG = "bag"
    KIND_CHOICES = [
        (BUILDING, "Building"),
        (ROOM, "Room"),
        (CABINET, "Cabinet"),
        (SHELF, "Shelf"),
        (FREEZER, "Freezer"),
        (BOX, "Box"),
        (CORE_TRAY, "Core tray"),
        (BAG, "Bag"),
    ]
    CONTAINER_KINDS = frozenset({BOX, CORE_TRAY, BAG})

    parent = models.ForeignKey(
        "self",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="children",
        help_text="The place or container this one is inside of.",
    )
    kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    code = models.CharField(
        max_length=CODE_MAX_LENGTH,
        unique=True,
        validators=[validate_code],
        help_text=(
            "Short code for labels. Upper-case letters and digits, without"
            " 0, O, 1, I and L."
        ),
    )
    label = models.CharField(max_length=200)
    conditions = models.CharField(
        max_length=200,
        blank=True,
        help_text='Storage conditions, e.g. "light-tight" or "4 °C".',
    )
    active = models.BooleanField(
        default=True,
        help_text="Inactive locations are kept for history but not offered.",
    )

    class Meta:
        """Ordering and names of StorageLocation."""

        ordering = ["code"]
        verbose_name = "storage location"

    def __str__(self) -> str:
        """Return the labels from the top down, joined by PATH_SEPARATOR."""
        return PATH_SEPARATOR.join(node.label for node in self.ancestry())

    @property
    def is_container(self) -> bool:
        """Whether this is a movable container rather than a fixed place."""
        return self.kind in self.CONTAINER_KINDS

    def ancestry(self) -> list[StorageLocation]:
        """Return the chain from the top-level place down to this one.

        Stops at a location already seen, so a cycle written by a bulk
        update cannot loop forever.
        """
        chain: list[StorageLocation] = []
        seen: set[int | None] = set()
        node: StorageLocation | None = self
        while node is not None and node.pk not in seen:
            chain.append(node)
            if node.pk is not None:
                seen.add(node.pk)
            node = node.parent
        chain.reverse()
        return chain

    def subtree_ids(self) -> set[int]:
        """Return the ids of this location and everything inside it.

        One query per level of nesting. Ids already seen are not followed
        again, so a cycle cannot loop forever.
        """
        ids: set[int] = {self.pk}
        frontier = {self.pk}
        while frontier:
            frontier = (
                set(
                    StorageLocation.objects.filter(
                        parent_id__in=frontier
                    ).values_list("id", flat=True)
                )
                - ids
            )
            ids |= frontier
        return ids

    def clean_fields(self, exclude: object = None) -> None:
        """Upper-case and trim the code before it is validated."""
        if self.code:
            self.code = self.code.strip().upper()
        super().clean_fields(exclude=exclude)  # type: ignore[arg-type]

    def clean(self) -> None:
        """Reject a place inside a container and a parent cycle."""
        parent = self.parent
        if parent is None:
            return
        if parent.is_container and not self.is_container:
            raise ValidationError(
                {
                    "parent": (
                        f"A {self.get_kind_display().lower()} cannot be"  # pyright: ignore[reportAttributeAccessIssue]  # Django-generated choices-field accessor
                        f" inside a {parent.get_kind_display().lower()}."  # pyright: ignore[reportAttributeAccessIssue]  # see above
                    )
                }
            )
        if self.pk is not None and any(
            node.pk == self.pk for node in parent.ancestry()
        ):
            raise ValidationError(
                {
                    "parent": (
                        "A storage location cannot be inside itself or"
                        " inside one of the locations it contains."
                    )
                }
            )

    def save(self, *args: object, **kwargs: object) -> None:
        """Validate on every save path, then save."""
        self.full_clean()
        super().save(*args, **kwargs)


class CustodyEvent(BaseModel):
    """Something that happened to a sample, a core section or a container.

    Append-only: a correction is a new event, not an edit. The current
    state of the object (Sample.current_storage and custody_status, or a
    container's parent) follows the event with the latest `at`, ties
    broken by id, so a backdated event does not overwrite a newer state.
    Write events through logistics.services.record_custody_event().

    Attributes:
        sample (ForeignKey): The sample, if the event is about one.
        core_section (ForeignKey): The core section, if about one.
        container (ForeignKey): The container (box, core tray, bag), if
            about one. Exactly one of the three is set.
        kind (CharField): What happened; see KIND_RULES for what each kind
            needs and the custody status it leads to.
        to_storage (ForeignKey): Where the object went.
        organisation (ForeignKey): The organisation it was shipped to,
            received from or returned to.
        at (DateTimeField): When it happened, not when it was entered.
        by (ForeignKey): Who physically did it. created_by records who
            entered the event.
        note (TextField): Free remarks. Required after consumed, disposed
            or split, as the reason for a correction.
    """

    STORED = "stored"
    MOVED = "moved"
    DERIVED = "derived"
    SPLIT = "split"
    SHIPPED = "shipped"
    RECEIVED = "received"
    RETURNED_TO_OWNER = "returned_to_owner"
    CONSUMED = "consumed"
    DISPOSED = "disposed"
    KIND_CHOICES = [
        (STORED, "Stored"),
        (MOVED, "Moved"),
        (DERIVED, "Derived"),
        (SPLIT, "Split"),
        (SHIPPED, "Shipped"),
        (RECEIVED, "Received"),
        (RETURNED_TO_OWNER, "Returned to owner"),
        (CONSUMED, "Consumed"),
        (DISPOSED, "Disposed"),
    ]
    # kind: (needs to_storage, needs organisation, custody status after).
    KIND_RULES = {
        STORED: (True, False, choices.IN_STORAGE),
        MOVED: (True, False, choices.IN_STORAGE),
        DERIVED: (True, False, choices.IN_STORAGE),
        SPLIT: (False, False, choices.SPLIT),
        SHIPPED: (False, True, choices.AT_EXTERNAL),
        RECEIVED: (True, True, choices.IN_STORAGE),
        RETURNED_TO_OWNER: (False, True, choices.RETURNED_TO_OWNER),
        CONSUMED: (False, False, choices.CONSUMED),
        DISPOSED: (False, False, choices.DISPOSED),
    }
    # Kinds that make no sense for a container.
    NOT_FOR_CONTAINERS = frozenset({DERIVED, SPLIT, CONSUMED})

    sample = models.ForeignKey(
        "field_data.Sample",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="custody_events",
    )
    core_section = models.ForeignKey(
        "field_data.CoreSection",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="custody_events",
    )
    container = models.ForeignKey(
        StorageLocation,
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="custody_events",
        help_text="A box, core tray or bag that moves as a whole.",
    )
    kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    to_storage = models.ForeignKey(
        StorageLocation,
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="custody_arrivals",
        help_text="Where it went.",
    )
    organisation = models.ForeignKey(
        "prototype.Organisation",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="custody_events",
        help_text="Shipped to, received from or returned to.",
    )
    at = models.DateTimeField(
        default=timezone.now,
        help_text="When it happened, not when it was entered.",
    )
    by = models.ForeignKey(
        "prototype.Researcher",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="custody_events",
        help_text="Who physically did it.",
    )
    note = models.TextField(blank=True)

    class Meta:
        """Exactly one subject; newest first."""

        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(
                        sample__isnull=False,
                        core_section__isnull=True,
                        container__isnull=True,
                    )
                    | models.Q(
                        sample__isnull=True,
                        core_section__isnull=False,
                        container__isnull=True,
                    )
                    | models.Q(
                        sample__isnull=True,
                        core_section__isnull=True,
                        container__isnull=False,
                    )
                ),
                name="custody_event_exactly_one_subject",
            ),
        ]
        ordering = ["-at", "-id"]
        verbose_name = "custody event"

    def __str__(self) -> str:
        """Return kind, subject and date, e.g. "Moved: S-12 (2026-12-11)"."""
        return (
            f"{self.get_kind_display()}: {self.subject}"  # pyright: ignore[reportAttributeAccessIssue]  # Django-generated choices-field accessor
            f" ({self.at:%Y-%m-%d})"
        )

    @property
    def subject(self) -> models.Model | None:
        """The sample, core section or container the event is about."""
        return self.sample or self.core_section or self.container

    @property
    def status_after(self) -> str:
        """The custody status this event leads to."""
        return self.KIND_RULES[self.kind][2]

    def clean(self) -> None:
        """Check subject, the fields the kind needs, and final states."""
        errors: dict[str, list[str]] = {}
        self._check_subject(errors)
        if self.kind in self.KIND_RULES:
            self._check_kind_fields(errors)
        if (
            self.to_storage is not None
            and self.pk is None
            and not self.to_storage.active
        ):
            errors.setdefault("to_storage", []).append(
                f"{self.to_storage} is inactive."
            )
        if errors:
            raise ValidationError(errors)

    def _check_subject(self, errors: dict[str, list[str]]) -> None:
        """Exactly one subject; containers and splits fit their subject."""
        subjects = [
            obj
            for obj in (self.sample, self.core_section, self.container)
            if obj is not None
        ]
        if len(subjects) != 1:
            errors.setdefault("__all__", []).append(
                "A custody event is about exactly one sample, core section"
                " or container."
            )
            return
        if self.container is not None:
            if not self.container.is_container:
                errors.setdefault("container", []).append(
                    f"{self.container} is a fixed place, not a box, core"
                    " tray or bag."
                )
            if self.kind in self.NOT_FOR_CONTAINERS:
                errors.setdefault("kind", []).append(
                    "Containers are not derived, split or consumed."
                )
        if self.kind == self.SPLIT and self.core_section is None:
            errors.setdefault("kind", []).append(
                "Only core sections are split."
            )

    def _check_kind_fields(self, errors: dict[str, list[str]]) -> None:
        """to_storage and organisation are set exactly when the kind needs."""
        needs_storage, needs_organisation, _ = self.KIND_RULES[self.kind]
        label = self.get_kind_display().lower()  # pyright: ignore[reportAttributeAccessIssue]  # Django-generated choices-field accessor
        for field, needed, value in (
            ("to_storage", needs_storage, self.to_storage),
            ("organisation", needs_organisation, self.organisation),
        ):
            if needed and value is None:
                errors.setdefault(field, []).append(
                    f'"{label}" needs this field.'
                )
            elif not needed and value is not None:
                errors.setdefault(field, []).append(
                    f'"{label}" does not use this field.'
                )

    def save(self, *args: object, **kwargs: object) -> None:
        """Validate on every save path, then save."""
        self.full_clean()
        super().save(*args, **kwargs)
