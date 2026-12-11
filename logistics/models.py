"""Models of the logistics app: where samples and cores are kept.

StorageLocation is a register of places (buildings, rooms, shelves,
freezers) and movable containers (boxes, core trays, bags), nested through
`parent`. It belongs to the institution, not to a project: every user with
a role sees the structure, the "Laboratory" group edits it (#358).

Custody events (#360) will record what is stored where and move containers
between places.
"""

from __future__ import annotations

from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models

from prototype.models import BaseModel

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
