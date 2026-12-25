"""Models of the logistics app: where samples and cores are kept.

StorageLocation is a register of places (buildings, rooms, shelves,
freezers) and movable containers (boxes, core trays, bags), nested through
`parent`. It belongs to the institution, not to a project: every user with
a role sees the structure, the "Laboratory" group edits it (#358).

CustodyEvent (#360) records what happened to a sample, a core section or a
container: stored, moved, shipped, consumed. The events are append-only;
logistics.services.record_custody_event() writes them and keeps the
current state of the object in step.

Order and OrderItem (#362) record who hands samples to whom: to a student
assistant inside the institution, to an external lab, or from an external
client as a service. Shipping and receiving stay custody events.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models, transaction
from django.utils import timezone

from prototype.models import BaseModel

from . import choices

if TYPE_CHECKING:
    from collections.abc import Iterable

    from django.db.models import QuerySet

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
        custody_status (CharField): For a container, the custody status
            after its latest custody event (#408). Places stay "unknown".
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
    custody_status = models.CharField(
        max_length=20,
        choices=choices.CUSTODY_STATUS_CHOICES,
        default=choices.UNKNOWN,
        editable=False,
        help_text="For a container: custody status after its latest event.",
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
        order_item (ForeignKey): The order item the event belongs to, e.g.
            a sample shipped for an outgoing order. Samples only.
        via (ForeignKey): For an event of an object inside a container, the
            container's event it follows from (#408). Such an event names
            the container the object is in as to_storage, whatever its
            kind, so the object stays in the container.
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
    order_item = models.ForeignKey(
        "OrderItem",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="custody_events",
        help_text="The order this event belongs to, if any.",
    )
    via = models.ForeignKey(
        "self",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="derived_events",
        help_text="The container's event this one follows from.",
    )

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
        if self.via is not None:
            self._check_via(self.via, errors)
        elif self.kind in self.KIND_RULES:
            self._check_kind_fields(errors)
        if (
            self.to_storage is not None
            and self.pk is None
            and not self.to_storage.active
        ):
            errors.setdefault("to_storage", []).append(
                f"{self.to_storage} is inactive."
            )
        if (
            self.order_item is not None
            and self.order_item.sample_id != self.sample_id  # pyright: ignore[reportAttributeAccessIssue]  # FK *_id attribute, no django-stubs plugin in basedpyright
        ):
            errors.setdefault("order_item", []).append(
                f"Order item {self.order_item} is not about this sample."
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

    def _check_via(
        self, via: CustodyEvent, errors: dict[str, list[str]]
    ) -> None:
        """An event via a container's event repeats it inside the container.

        Kind, organisation and time are the container event's; to_storage
        is the container the object is in, also for kinds that take none.
        """
        if via.container is None:
            errors.setdefault("via", []).append(
                "Only a container's event is passed on to its contents."
            )
            return
        if (self.kind, self.organisation_id, self.at) != (  # pyright: ignore[reportAttributeAccessIssue]  # FK *_id attribute, no django-stubs plugin in basedpyright
            via.kind,
            via.organisation_id,  # pyright: ignore[reportAttributeAccessIssue]  # see above
            via.at,
        ):
            errors.setdefault("via", []).append(
                "An event via a container has the container event's kind,"
                " organisation and time."
            )
        if self.to_storage is None or not self.to_storage.is_container:
            errors.setdefault("to_storage", []).append(
                "Name the container the object is in."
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


class Order(BaseModel):
    """Samples handed over inside the institution, sent out, or received.

    The status is the same for every direction; only an open order grants
    access to its samples (#363). Shipping, receiving and returning are
    custody events, not order states. CGDB keeps no prices: the billing
    reference points to the finance system.

    Attributes:
        reference (CharField): Unique reference, e.g. "2026-031".
        direction (CharField): Internal handover, outgoing to an external
            lab, or incoming as a service for an external client.
        responsible (ForeignKey): The researcher who runs the order.
        assignees (ManyToManyField): Researchers who do the work. Those with
            a login get access through it (#363); others are documented.
        requested_by (ForeignKey): The external client of an incoming
            service order.
        organisation (ForeignKey): The external lab of an outgoing order,
            or the client's organisation of an incoming one. Empty for
            internal handovers.
        lab (ForeignKey): The research group whose lab does the work of an
            incoming order. Its head leads the service project (#364).
        project (OneToOneField): The service project of an incoming order.
            Created on the first save when left empty (#364). Its
            principal investigators manage the order.
        requested_analysis (CharField): What is to be done.
        status (CharField): Draft, open, completed or cancelled.
        due_date (DateField): When the work should be done.
        billing_reference (CharField): Quote or invoice number from the
            finance system.
        note (TextField): Free remarks.
    """

    INTERNAL_HANDOVER = "internal_handover"
    OUTGOING_EXTERNAL = "outgoing_external"
    INCOMING_SERVICE = "incoming_service"
    DIRECTION_CHOICES = [
        (INTERNAL_HANDOVER, "Internal handover"),
        (OUTGOING_EXTERNAL, "Outgoing to an external lab"),
        (INCOMING_SERVICE, "Incoming service"),
    ]
    DRAFT = "draft"
    OPEN = "open"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    STATUS_CHOICES = [
        (DRAFT, "Draft"),
        (OPEN, "Open"),
        (COMPLETED, "Completed"),
        (CANCELLED, "Cancelled"),
    ]

    reference = models.CharField(
        max_length=40, unique=True, help_text='E.g. "2026-031".'
    )
    direction = models.CharField(max_length=20, choices=DIRECTION_CHOICES)
    responsible = models.ForeignKey(
        "prototype.Researcher",
        on_delete=models.RESTRICT,
        related_name="responsible_orders",
        help_text="Who runs the order.",
    )
    assignees = models.ManyToManyField(
        "prototype.Researcher",
        blank=True,
        related_name="assigned_orders",
        help_text=(
            "Who does the work. People without a login are recorded but get"
            " no access."
        ),
    )
    requested_by = models.ForeignKey(
        "prototype.Researcher",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="requested_orders",
        help_text="The external client. Incoming service orders only.",
    )
    organisation = models.ForeignKey(
        "prototype.Organisation",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="orders",
        help_text=(
            "The external lab, or the client's organisation. Empty for"
            " internal handovers."
        ),
    )
    lab = models.ForeignKey(
        "prototype.ResearchGroup",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="orders",
        help_text=(
            "The lab that does the work. Required for incoming service"
            " orders; its head leads the service project."
        ),
    )
    project = models.OneToOneField(
        "prototype.Project",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="service_order",
        help_text=(
            "The service project of an incoming service order. Leave empty"
            " to create a new one; empty for other directions."
        ),
    )
    requested_analysis = models.CharField(max_length=200, blank=True)
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default=DRAFT
    )
    due_date = models.DateField(null=True, blank=True)
    billing_reference = models.CharField(
        max_length=100,
        blank=True,
        help_text="Quote or invoice number from the finance system.",
    )
    note = models.TextField(blank=True)

    class Meta:
        """Newest reference first."""

        ordering = ["-reference"]

    def __str__(self) -> str:
        """Return the reference."""
        return self.reference

    def clean(self) -> None:
        """Check the fields each direction uses, and open outgoing orders.

        An incoming order without an organisation takes its client's.
        """
        if (
            self.direction == self.INCOMING_SERVICE
            and self.organisation is None
            and self.requested_by is not None
        ):
            self.organisation = self.requested_by.organisation
        errors: dict[str, list[str]] = {}
        self._check_direction_fields(errors)
        self._check_completion(errors)
        if self.pk is not None and self.is_open_outgoing:
            busy = samples_in_other_open_outgoing_orders(
                self.items.values_list("sample_id", flat=True),  # pyright: ignore[reportAttributeAccessIssue]  # reverse FK related_name accessor
                exclude_order=self,
            )
            if busy:
                errors.setdefault("status", []).append(
                    "Already in another open outgoing order: "
                    + ", ".join(busy)
                    + "."
                )
        if errors:
            raise ValidationError(errors)

    def _check_direction_fields(self, errors: dict[str, list[str]]) -> None:
        """Each direction uses its own fields."""
        service = self.direction == self.INCOMING_SERVICE
        if service:
            self._check_service_fields(errors)
        for field in ("requested_by", "project"):
            if not service and getattr(self, field) is not None:
                errors.setdefault(field, []).append(
                    "Only incoming service orders have this field."
                )
        has_organisation = self.organisation is not None
        if self.direction == self.INTERNAL_HANDOVER and has_organisation:
            errors.setdefault("organisation", []).append(
                "An internal handover has no external organisation."
            )
        if self.direction == self.OUTGOING_EXTERNAL and not has_organisation:
            errors.setdefault("organisation", []).append(
                "Name the external lab the samples go to."
            )

    def _check_service_fields(self, errors: dict[str, list[str]]) -> None:
        """An incoming order names its lab, with a head, and an external client."""
        if self.lab is None:
            errors.setdefault("lab", []).append(
                "Name the lab that does the work."
            )
        elif self.lab.head_of_group is None:
            errors.setdefault("lab", []).append(
                f"Set the head of {self.lab} first: they lead the service"
                " project."
            )
        client = self.requested_by
        if client is None:
            errors.setdefault("requested_by", []).append(
                "Name the external client."
            )
        elif client.position != "EX" or client.organisation is None:
            errors.setdefault("requested_by", []).append(
                "The client is a researcher with the position External and"
                " an organisation."
            )

    def _check_completion(self, errors: dict[str, list[str]]) -> None:
        """An order is completed only when no item is open any more (#365).

        Mark failed and unmeasurable samples as such before completing.
        """
        if self.status != self.COMPLETED or self.pk is None:
            return
        still_open = list(
            OrderItem.objects.filter(order=self, item_status=OrderItem.OPEN)
            .order_by("sample__identifier")
            .values_list("sample__identifier", flat=True)
        )
        if still_open:
            errors.setdefault("status", []).append(
                "These items are still open: "
                + ", ".join(still_open)
                + ". Set each to done, failed or not measurable first."
            )

    @property
    def is_open_outgoing(self) -> bool:
        """Whether this order holds its samples for an external lab now."""
        return (
            self.direction == self.OUTGOING_EXTERNAL
            and self.status == self.OPEN
        )

    def save(self, *args: object, **kwargs: object) -> None:
        """Validate on every save path, then save.

        An incoming service order without a project gets a new service
        project (#364).
        """
        self.full_clean()
        with transaction.atomic():
            if (
                self.direction == self.INCOMING_SERVICE
                and self.project is None
            ):
                # Imported here: logistics.services imports this module.
                from .services import create_service_project

                self.project = create_service_project(self)
            super().save(*args, **kwargs)


def samples_in_other_open_outgoing_orders(
    sample_ids: Iterable[int] | QuerySet[Any, Any], exclude_order: Order | None
) -> list[str]:
    """Describe samples of *sample_ids* in an open outgoing order.

    Returns "sample (order)" strings, one per hit, for error messages.
    """
    items = OrderItem.objects.filter(
        sample_id__in=sample_ids,
        order__direction=Order.OUTGOING_EXTERNAL,
        order__status=Order.OPEN,
    ).select_related("sample", "order")
    if exclude_order is not None and exclude_order.pk is not None:
        items = items.exclude(order=exclude_order)
    return [f"{item.sample} ({item.order})" for item in items]


class OrderItem(BaseModel):
    """One sample of an order.

    Attributes:
        order (ForeignKey): The order.
        sample (ForeignKey): The sample. Once per order.
        external_id (CharField): The external lab's number for the sample,
            or the client's own identifier.
        item_status (CharField): Open, done, failed or not measurable.
        note (TextField): Free remarks.
    """

    OPEN = "open"
    DONE = "done"
    FAILED = "failed"
    NOT_MEASURABLE = "not_measurable"
    ITEM_STATUS_CHOICES = [
        (OPEN, "Open"),
        (DONE, "Done"),
        (FAILED, "Failed"),
        (NOT_MEASURABLE, "Not measurable"),
    ]

    order = models.ForeignKey(
        Order, on_delete=models.CASCADE, related_name="items"
    )
    sample = models.ForeignKey(
        "field_data.Sample",
        on_delete=models.RESTRICT,
        related_name="order_items",
    )
    external_id = models.CharField(
        verbose_name="external ID",
        max_length=100,
        blank=True,
        help_text="The external lab's number, or the client's identifier.",
    )
    item_status = models.CharField(
        max_length=20, choices=ITEM_STATUS_CHOICES, default=OPEN
    )
    note = models.TextField(blank=True)

    class Meta:
        """A sample appears once per order."""

        constraints = [
            models.UniqueConstraint(
                fields=["order", "sample"],
                name="unique_sample_per_order",
            ),
        ]
        ordering = ["order", "sample__identifier"]

    def __str__(self) -> str:
        """Return order and sample, e.g. "2026-031: S-12"."""
        return f"{self.order}: {self.sample}"

    def clean(self) -> None:
        """A sample is in at most one open outgoing order."""
        if (
            self.order_id is None  # pyright: ignore[reportAttributeAccessIssue]  # FK *_id attribute, no django-stubs plugin in basedpyright
            or self.sample_id is None  # pyright: ignore[reportAttributeAccessIssue]  # see above
            or not self.order.is_open_outgoing
        ):
            return
        busy = samples_in_other_open_outgoing_orders(
            [self.sample_id],  # pyright: ignore[reportAttributeAccessIssue]  # see above
            exclude_order=self.order,
        )
        if busy:
            raise ValidationError(
                {
                    "sample": (
                        "Already in another open outgoing order: "
                        + ", ".join(busy)
                        + "."
                    )
                }
            )

    def save(self, *args: object, **kwargs: object) -> None:
        """Validate on every save path, then save."""
        self.full_clean()
        super().save(*args, **kwargs)
