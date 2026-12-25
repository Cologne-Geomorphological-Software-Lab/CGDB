"""Tests for custody events and the current state of objects (#360).

Covers record_custody_event() (state from the latest event, required
fields per kind, final states, containers), the events written for new
subsamples and split core sections, and the admin: actions, history tab,
filters, the read-only event list, the contents of a location and the
core section page.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Any, ClassVar

from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
from django.contrib.auth.models import Group, User
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from guardian.shortcuts import assign_perm
from rest_framework.test import APIClient

from field_data.consistency import split_core_section
from field_data.models import CoreSection, ExposureType, Location, Sample
from logistics import choices
from logistics.models import CustodyEvent, StorageLocation
from logistics.services import record_custody_event
from prototype.models import Organisation, Project
from prototype.tests.roles import give_role


def _place(
    code: str,
    kind: str = StorageLocation.ROOM,
    parent: StorageLocation | None = None,
) -> StorageLocation:
    return StorageLocation.objects.create(
        code=code, kind=kind, parent=parent, label=f"Label {code}"
    )


class _Setup(TestCase):
    """A room with a shelf and a box, a project with samples, a lab."""

    project: ClassVar[Project]
    room: ClassVar[StorageLocation]
    shelf: ClassVar[StorageLocation]
    box: ClassVar[StorageLocation]
    lab: ClassVar[Organisation]

    @classmethod
    def setUpTestData(cls) -> None:
        cls.project = Project.objects.create(
            title="Custody", label="CUS01", status="ACTIVE"
        )
        cls.room = _place("RM")
        cls.shelf = _place("SH", StorageLocation.SHELF, cls.room)
        cls.box = _place("BX", StorageLocation.BOX, cls.shelf)
        cls.lab = Organisation.objects.create(name="Partner lab", kind="lab")

    def sample(self, identifier: str = "S1", **kwargs: object) -> Sample:
        return Sample.objects.create(
            identifier=identifier, project=self.project, **kwargs
        )


class StateTest(_Setup):
    """The current state follows the event with the latest `at`."""

    def test_new_sample_has_unknown_custody(self) -> None:
        sample = self.sample()
        self.assertEqual(sample.custody_status, choices.UNKNOWN)
        self.assertIsNone(sample.current_storage)

    def test_stored_sets_storage_and_status(self) -> None:
        sample = self.sample()
        record_custody_event(
            sample=sample, kind=CustodyEvent.STORED, to_storage=self.box
        )
        sample.refresh_from_db()
        self.assertEqual(sample.current_storage, self.box)
        self.assertEqual(sample.custody_status, choices.IN_STORAGE)

    def test_backdated_event_does_not_overwrite_a_newer_state(self) -> None:
        sample = self.sample()
        now = timezone.now()
        record_custody_event(
            sample=sample, kind=CustodyEvent.STORED, to_storage=self.box, at=now
        )
        record_custody_event(
            sample=sample,
            kind=CustodyEvent.MOVED,
            to_storage=self.shelf,
            at=now - timedelta(days=3),
        )
        sample.refresh_from_db()
        self.assertEqual(sample.current_storage, self.box)

    def test_same_time_goes_to_the_later_entry(self) -> None:
        sample = self.sample()
        now = timezone.now()
        for target in (self.box, self.shelf):
            record_custody_event(
                sample=sample,
                kind=CustodyEvent.MOVED,
                to_storage=target,
                at=now,
            )
        sample.refresh_from_db()
        self.assertEqual(sample.current_storage, self.shelf)

    def test_shipping_leaves_no_storage(self) -> None:
        sample = self.sample()
        record_custody_event(
            sample=sample, kind=CustodyEvent.STORED, to_storage=self.box
        )
        record_custody_event(
            sample=sample, kind=CustodyEvent.SHIPPED, organisation=self.lab
        )
        sample.refresh_from_db()
        self.assertIsNone(sample.current_storage)
        self.assertEqual(sample.custody_status, choices.AT_EXTERNAL)

    def test_event_updates_the_instance_passed_in(self) -> None:
        sample = self.sample()
        record_custody_event(
            sample=sample, kind=CustodyEvent.STORED, to_storage=self.box
        )
        self.assertEqual(sample.current_storage, self.box)


class EventRulesTest(_Setup):
    """Each kind needs its fields; final states need a reason."""

    def test_move_without_destination_is_rejected(self) -> None:
        sample = self.sample()
        with self.assertRaises(ValidationError) as ctx:
            record_custody_event(sample=sample, kind=CustodyEvent.MOVED)
        self.assertIn("to_storage", ctx.exception.message_dict)
        self.assertFalse(CustodyEvent.objects.exists())

    def test_shipping_needs_an_organisation(self) -> None:
        with self.assertRaises(ValidationError) as ctx:
            record_custody_event(
                sample=self.sample(), kind=CustodyEvent.SHIPPED
            )
        self.assertIn("organisation", ctx.exception.message_dict)

    def test_consumed_takes_no_destination(self) -> None:
        with self.assertRaises(ValidationError) as ctx:
            record_custody_event(
                sample=self.sample(),
                kind=CustodyEvent.CONSUMED,
                to_storage=self.box,
            )
        self.assertIn("to_storage", ctx.exception.message_dict)

    def test_inactive_destination_is_rejected(self) -> None:
        old = _place("ADR", StorageLocation.SHELF, self.room)
        old.active = False
        old.save()
        with self.assertRaises(ValidationError) as ctx:
            record_custody_event(
                sample=self.sample(), kind=CustodyEvent.STORED, to_storage=old
            )
        self.assertIn("to_storage", ctx.exception.message_dict)

    def test_only_core_sections_are_split(self) -> None:
        with self.assertRaises(ValidationError) as ctx:
            record_custody_event(sample=self.sample(), kind=CustodyEvent.SPLIT)
        self.assertIn("kind", ctx.exception.message_dict)

    def test_event_after_consumed_needs_a_note(self) -> None:
        sample = self.sample()
        record_custody_event(sample=sample, kind=CustodyEvent.CONSUMED)
        with self.assertRaises(ValidationError) as ctx:
            record_custody_event(
                sample=sample, kind=CustodyEvent.MOVED, to_storage=self.box
            )
        self.assertIn("note", ctx.exception.message_dict)
        record_custody_event(
            sample=sample,
            kind=CustodyEvent.MOVED,
            to_storage=self.box,
            note="Consumed by mistake; half of it is left.",
        )
        sample.refresh_from_db()
        self.assertEqual(sample.custody_status, choices.IN_STORAGE)

    def test_two_subjects_are_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            record_custody_event(
                sample=self.sample(),
                container=self.box,
                kind=CustodyEvent.MOVED,
                to_storage=self.shelf,
            )

    def test_database_refuses_an_event_without_subject(self) -> None:
        with transaction.atomic(), self.assertRaises(IntegrityError):
            CustodyEvent.objects.bulk_create(
                [CustodyEvent(kind=CustodyEvent.CONSUMED)]
            )


class ContainerTest(_Setup):
    """An event for a container moves the container with its contents."""

    def test_moving_a_box_changes_its_parent(self) -> None:
        other_shelf = _place("SH2", StorageLocation.SHELF, self.room)
        sample = self.sample()
        record_custody_event(
            sample=sample, kind=CustodyEvent.STORED, to_storage=self.box
        )
        record_custody_event(
            container=self.box, kind=CustodyEvent.MOVED, to_storage=other_shelf
        )
        self.box.refresh_from_db()
        sample.refresh_from_db()
        self.assertEqual(self.box.parent, other_shelf)
        self.assertEqual(sample.current_storage, self.box)

    def test_shipped_box_keeps_its_last_place(self) -> None:
        """Its path still says where it came from (#408)."""
        record_custody_event(
            container=self.box, kind=CustodyEvent.MOVED, to_storage=self.shelf
        )
        record_custody_event(
            container=self.box, kind=CustodyEvent.SHIPPED, organisation=self.lab
        )
        self.box.refresh_from_db()
        self.assertEqual(self.box.parent, self.shelf)
        self.assertEqual(self.box.custody_status, choices.AT_EXTERNAL)

    def test_box_has_the_status_of_its_latest_event(self) -> None:
        self.assertEqual(self.box.custody_status, choices.UNKNOWN)
        record_custody_event(
            container=self.box, kind=CustodyEvent.MOVED, to_storage=self.shelf
        )
        self.box.refresh_from_db()
        self.assertEqual(self.box.custody_status, choices.IN_STORAGE)

    def test_backdated_move_is_the_last_place_before_shipping(self) -> None:
        other_shelf = _place("SH2", StorageLocation.SHELF, self.room)
        now = timezone.now()
        record_custody_event(
            container=self.box,
            kind=CustodyEvent.MOVED,
            to_storage=self.shelf,
            at=now - timedelta(days=3),
        )
        record_custody_event(
            container=self.box,
            kind=CustodyEvent.SHIPPED,
            organisation=self.lab,
            at=now,
        )
        record_custody_event(
            container=self.box,
            kind=CustodyEvent.MOVED,
            to_storage=other_shelf,
            at=now - timedelta(days=1),
        )
        self.box.refresh_from_db()
        self.assertEqual(self.box.parent, other_shelf)
        self.assertEqual(self.box.custody_status, choices.AT_EXTERNAL)

    def test_box_cannot_move_into_itself(self) -> None:
        with self.assertRaises(ValidationError) as ctx:
            record_custody_event(
                container=self.box, kind=CustodyEvent.MOVED, to_storage=self.box
            )
        self.assertIn("to_storage", ctx.exception.message_dict)
        self.assertFalse(CustodyEvent.objects.exists())

    def test_fixed_place_is_not_a_container(self) -> None:
        with self.assertRaises(ValidationError) as ctx:
            record_custody_event(
                container=self.shelf,
                kind=CustodyEvent.MOVED,
                to_storage=self.room,
            )
        self.assertIn("container", ctx.exception.message_dict)

    def test_subtree_contains_everything_inside(self) -> None:
        self.assertEqual(
            self.room.subtree_ids(), {self.room.pk, self.shelf.pk, self.box.pk}
        )


class ViaTest(_Setup):
    """An event via a container's event repeats it inside the container."""

    def _shipped_box(self) -> CustodyEvent:
        return record_custody_event(
            container=self.box, kind=CustodyEvent.SHIPPED, organisation=self.lab
        )

    def test_via_names_the_container_also_when_shipped(self) -> None:
        via = self._shipped_box()
        sample = self.sample()
        event = CustodyEvent(
            sample=sample,
            kind=via.kind,
            organisation=self.lab,
            at=via.at,
            to_storage=self.box,
            via=via,
        )
        event.full_clean()

    def test_via_needs_the_container(self) -> None:
        via = self._shipped_box()
        event = CustodyEvent(
            sample=self.sample(),
            kind=via.kind,
            organisation=self.lab,
            at=via.at,
            via=via,
        )
        with self.assertRaises(ValidationError) as ctx:
            event.full_clean()
        self.assertIn("to_storage", ctx.exception.message_dict)

    def test_via_repeats_kind_organisation_and_time(self) -> None:
        via = self._shipped_box()
        event = CustodyEvent(
            sample=self.sample(),
            kind=CustodyEvent.DISPOSED,
            at=via.at,
            to_storage=self.box,
            via=via,
        )
        with self.assertRaises(ValidationError) as ctx:
            event.full_clean()
        self.assertIn("via", ctx.exception.message_dict)

    def test_via_is_a_container_event(self) -> None:
        sample_event = record_custody_event(
            sample=self.sample("S0"), kind=CustodyEvent.STORED, to_storage=self.box
        )
        event = CustodyEvent(
            sample=self.sample(),
            kind=sample_event.kind,
            at=sample_event.at,
            to_storage=self.box,
            via=sample_event,
        )
        with self.assertRaises(ValidationError) as ctx:
            event.full_clean()
        self.assertIn("via", ctx.exception.message_dict)


class ContentsTest(_Setup):
    """An event for a container is repeated for its contents (#408)."""

    def _stored(self, identifier: str, place: StorageLocation, **kw: Any) -> Sample:
        sample = self.sample(identifier)
        record_custody_event(
            sample=sample, kind=CustodyEvent.STORED, to_storage=place, **kw
        )
        return sample

    def _ship_box(self, **kw: Any) -> CustodyEvent:
        return record_custody_event(
            container=self.box,
            kind=CustodyEvent.SHIPPED,
            organisation=self.lab,
            **kw,
        )

    def test_sample_in_a_shipped_box_is_at_external(self) -> None:
        sample = self._stored("S1", self.box)
        shipped = self._ship_box()
        sample.refresh_from_db()
        self.assertEqual(sample.custody_status, choices.AT_EXTERNAL)
        self.assertEqual(sample.current_storage, self.box)
        event = sample.custody_events.get(via=shipped)  # pyright: ignore[reportAttributeAccessIssue]  # reverse FK related_name accessor
        self.assertEqual(event.kind, CustodyEvent.SHIPPED)
        self.assertEqual(event.organisation, self.lab)
        self.assertEqual(event.at, shipped.at)

    def test_samples_elsewhere_are_left_alone(self) -> None:
        sample = self._stored("S1", self.shelf)
        self._ship_box()
        sample.refresh_from_db()
        self.assertEqual(sample.custody_status, choices.IN_STORAGE)
        self.assertEqual(sample.custody_events.count(), 1)  # pyright: ignore[reportAttributeAccessIssue]  # reverse FK related_name accessor

    def test_bag_in_the_box_and_its_sample_follow(self) -> None:
        bag = _place("BG", StorageLocation.BAG, self.box)
        sample = self._stored("S1", bag)
        shipped = self._ship_box()
        bag.refresh_from_db()
        sample.refresh_from_db()
        self.assertEqual(bag.custody_status, choices.AT_EXTERNAL)
        self.assertEqual(bag.parent, self.box)
        self.assertEqual(sample.custody_status, choices.AT_EXTERNAL)
        self.assertEqual(sample.current_storage, bag)
        bag_event = bag.custody_events.get()  # pyright: ignore[reportAttributeAccessIssue]  # reverse FK related_name accessor
        self.assertEqual(bag_event.via, shipped)
        self.assertEqual(sample.custody_events.get(via__isnull=False).via, bag_event)  # pyright: ignore[reportAttributeAccessIssue]  # see above

    def test_core_section_in_the_box_follows(self) -> None:
        borehole = Location.objects.create(
            identifier="BH1",
            data_source="internal",
            project=self.project,
            exposure_type=ExposureType.objects.create(
                main_type="B",
                abbreviation="BH",
                name_ger="Bohrung",
                name_en="Core",
            ),
        )
        section = CoreSection.objects.create(
            location=borehole,
            identifier="1",
            depth_top=Decimal(0),
            depth_bottom=Decimal(100),
        )
        record_custody_event(
            core_section=section, kind=CustodyEvent.STORED, to_storage=self.box
        )
        self._ship_box()
        section.refresh_from_db()
        self.assertEqual(section.custody_status, choices.AT_EXTERNAL)

    def test_move_of_the_box_keeps_the_sample_in_it(self) -> None:
        sample = self._stored("S1", self.box)
        other_shelf = _place("SH2", StorageLocation.SHELF, self.room)
        record_custody_event(
            container=self.box, kind=CustodyEvent.MOVED, to_storage=other_shelf
        )
        sample.refresh_from_db()
        self.assertEqual(sample.current_storage, self.box)
        self.assertEqual(sample.custody_status, choices.IN_STORAGE)
        self.assertEqual(sample.custody_events.count(), 2)  # pyright: ignore[reportAttributeAccessIssue]  # reverse FK related_name accessor

    def test_backdated_event_reaches_what_was_in_the_box_then(self) -> None:
        now = timezone.now()
        moved_out = self._stored("OUT", self.box, at=now - timedelta(days=3))
        record_custody_event(
            sample=moved_out,
            kind=CustodyEvent.MOVED,
            to_storage=self.shelf,
            at=now - timedelta(days=1),
        )
        came_later = self._stored("LATE", self.box, at=now - timedelta(days=1))
        self._ship_box(at=now - timedelta(days=2))
        moved_out.refresh_from_db()
        came_later.refresh_from_db()
        # The shipment is in the history, the later move decides the state.
        self.assertEqual(
            moved_out.custody_events.filter(via__isnull=False).count(), 1  # pyright: ignore[reportAttributeAccessIssue]  # reverse FK related_name accessor
        )
        self.assertEqual(moved_out.current_storage, self.shelf)
        self.assertEqual(moved_out.custody_status, choices.IN_STORAGE)
        self.assertEqual(came_later.custody_events.count(), 1)  # pyright: ignore[reportAttributeAccessIssue]  # see above
        self.assertEqual(came_later.custody_status, choices.IN_STORAGE)

    def test_consumed_sample_is_left_out(self) -> None:
        now = timezone.now()
        sample = self._stored("S1", self.box, at=now - timedelta(days=3))
        record_custody_event(
            sample=sample, kind=CustodyEvent.CONSUMED, at=now - timedelta(days=1)
        )
        self._ship_box(at=now - timedelta(days=2))
        sample.refresh_from_db()
        self.assertEqual(sample.custody_status, choices.CONSUMED)
        self.assertEqual(sample.custody_events.count(), 2)  # pyright: ignore[reportAttributeAccessIssue]  # reverse FK related_name accessor


class DerivedTest(_Setup):
    """New subsamples and core halves start where their source is."""

    def test_subsample_starts_where_its_parent_is(self) -> None:
        parent = self.sample("P")
        record_custody_event(
            sample=parent, kind=CustodyEvent.STORED, to_storage=self.box
        )
        child = self.sample("C", parent=parent)
        child.refresh_from_db()
        self.assertEqual(child.current_storage, self.box)
        self.assertEqual(
            list(child.custody_events.values_list("kind", flat=True)),  # pyright: ignore[reportAttributeAccessIssue]  # reverse FK related_name accessor
            [CustodyEvent.DERIVED],
        )
        self.assertEqual(parent.custody_events.count(), 1)  # pyright: ignore[reportAttributeAccessIssue]  # see above

    def test_subsample_of_an_unstored_parent_has_no_event(self) -> None:
        parent = self.sample("P")
        child = self.sample("C", parent=parent)
        self.assertFalse(child.custody_events.exists())  # pyright: ignore[reportAttributeAccessIssue]  # reverse FK related_name accessor

    def test_split_records_split_and_derived(self) -> None:
        borehole = Location.objects.create(
            identifier="BH1",
            data_source="internal",
            project=self.project,
            exposure_type=ExposureType.objects.create(
                main_type="B",
                abbreviation="BH",
                name_ger="Bohrung",
                name_en="Core",
            ),
        )
        section = CoreSection.objects.create(
            location=borehole,
            identifier="1",
            depth_top=Decimal(0),
            depth_bottom=Decimal(100),
        )
        record_custody_event(
            core_section=section,
            kind=CustodyEvent.STORED,
            to_storage=self.box,
        )
        halves = split_core_section(section)
        section.refresh_from_db()
        self.assertEqual(section.custody_status, choices.SPLIT)
        self.assertIsNone(section.current_storage)
        for half in halves:
            half.refresh_from_db()
            self.assertEqual(half.current_storage, self.box)
            self.assertEqual(half.custody_status, choices.IN_STORAGE)


class _AdminSetup(_Setup):
    """A member who may change the project, one who may only view it."""

    member: ClassVar[User]
    reader: ClassVar[User]

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.member = give_role(
            User.objects.create_user(username="cu_member", is_staff=True),
            "Researcher",
        )
        for perm in ("view_project", "add_project", "change_project"):
            assign_perm(perm, cls.member, cls.project)
        cls.reader = give_role(
            User.objects.create_user(username="cu_reader", is_staff=True),
            "Researcher",
        )
        assign_perm("view_project", cls.reader, cls.project)

    def run_action(
        self, action: str, objects: list[Sample], **data: object
    ) -> None:
        """Post *action* with its form for *objects*."""
        now = timezone.localtime()
        self.client.post(
            reverse("admin:field_data_sample_changelist"),
            {
                "action": action,
                ACTION_CHECKBOX_NAME: [obj.pk for obj in objects],
                "_apply_custody": "yes",
                "at_0": now.strftime("%Y-%m-%d"),
                "at_1": now.strftime("%H:%M:%S"),
                "by": "",
                "note": "",
                **data,
            },
        )


class AdminActionTest(_AdminSetup):
    """The changelist actions record events for changeable objects."""

    def test_move_to_records_stored_then_moved(self) -> None:
        sample = self.sample()
        self.client.force_login(self.member)
        self.run_action("move_to_storage", [sample], to_storage=self.box.pk)
        self.run_action("move_to_storage", [sample], to_storage=self.shelf.pk)
        kinds = list(
            sample.custody_events.order_by("id").values_list("kind", flat=True)  # pyright: ignore[reportAttributeAccessIssue]  # reverse FK related_name accessor
        )
        self.assertEqual(kinds, [CustodyEvent.STORED, CustodyEvent.MOVED])
        sample.refresh_from_db()
        self.assertEqual(sample.current_storage, self.shelf)

    def test_action_form_is_shown_first(self) -> None:
        sample = self.sample()
        self.client.force_login(self.member)
        response = self.client.post(
            reverse("admin:field_data_sample_changelist"),
            {"action": "mark_consumed", ACTION_CHECKBOX_NAME: [sample.pk]},
        )
        self.assertContains(response, "_apply_custody")
        self.assertNotContains(response, 'name="to_storage"')
        self.assertFalse(CustodyEvent.objects.exists())

    def test_mark_consumed_then_move_needs_a_note(self) -> None:
        sample = self.sample()
        self.client.force_login(self.member)
        self.run_action("mark_consumed", [sample])
        self.run_action("move_to_storage", [sample], to_storage=self.box.pk)
        sample.refresh_from_db()
        self.assertEqual(sample.custody_status, choices.CONSUMED)
        self.run_action(
            "move_to_storage",
            [sample],
            to_storage=self.box.pk,
            note="Rest found in the fridge.",
        )
        sample.refresh_from_db()
        self.assertEqual(sample.custody_status, choices.IN_STORAGE)

    def test_reader_records_nothing(self) -> None:
        sample = self.sample()
        self.client.force_login(self.reader)
        self.run_action("mark_disposed", [sample])
        self.assertFalse(CustodyEvent.objects.exists())

    def test_history_in_the_custody_tab_of_the_sample(self) -> None:
        """The Custody tab holds storage, status and history, newest first.

        A fieldset tab next to Properties and Tags, not an inline tab of
        the sample's tab bar (#219, before #406).
        """
        sample = self.sample()
        now = timezone.now()
        record_custody_event(
            sample=sample,
            kind=CustodyEvent.STORED,
            to_storage=self.box,
            at=now - timedelta(days=1),
            note="First shelf space",
        )
        record_custody_event(
            sample=sample,
            kind=CustodyEvent.MOVED,
            to_storage=self.shelf,
            at=now,
            note="Box was full",
        )
        self.client.force_login(self.reader)
        response = self.client.get(
            reverse("admin:field_data_sample_change", args=[sample.pk])
        )
        tabs = [
            fieldset.name
            for fieldset in response.context["adminform"]
            if "tab" in fieldset.classes
        ]
        self.assertEqual(tabs, ["Sample", "Properties", "Tags", "Custody"])
        self.assertNotContains(response, "#custody_events")
        page = response.content.decode()
        self.assertLess(page.index("Box was full"), page.index("First shelf"))

    def test_no_custody_tab_while_adding(self) -> None:
        self.client.force_login(self.member)
        response = self.client.get(reverse("admin:field_data_sample_add"))
        names = [fieldset.name for fieldset in response.context["adminform"]]
        self.assertNotIn("Custody", names)

    def test_storage_filter_includes_children(self) -> None:
        in_box = self.sample("A")
        record_custody_event(
            sample=in_box, kind=CustodyEvent.STORED, to_storage=self.box
        )
        self.sample("B")
        self.client.force_login(self.member)
        response = self.client.get(
            reverse("admin:field_data_sample_changelist"),
            {"storage": str(self.room.pk)},
        )
        self.assertEqual(list(response.context["cl"].result_list), [in_box])

    def test_api_shows_custody_read_only(self) -> None:
        sample = self.sample()
        record_custody_event(
            sample=sample, kind=CustodyEvent.STORED, to_storage=self.box
        )
        client = APIClient()
        client.force_authenticate(self.member)
        response: Any = client.get(f"/api/v1/samples/{sample.pk}/")
        row = response.json()
        self.assertEqual(row["current_storage"], self.box.pk)
        self.assertEqual(row["custody_status"], choices.IN_STORAGE)


class EventListTest(_AdminSetup):
    """The event list is read-only and scoped to visible objects."""

    def test_events_cannot_be_added_changed_or_deleted(self) -> None:
        event = record_custody_event(
            sample=self.sample(), kind=CustodyEvent.CONSUMED
        )
        self.client.force_login(self.member)
        for url in (
            reverse("admin:logistics_custodyevent_add"),
            reverse("admin:logistics_custodyevent_delete", args=[event.pk]),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)
        change = self.client.post(
            reverse("admin:logistics_custodyevent_change", args=[event.pk]),
            {"note": "edited"},
        )
        self.assertEqual(change.status_code, 403)

    def test_outsider_sees_container_events_only(self) -> None:
        record_custody_event(sample=self.sample(), kind=CustodyEvent.CONSUMED)
        box_event = record_custody_event(
            container=self.box, kind=CustodyEvent.MOVED, to_storage=self.room
        )
        outsider = give_role(
            User.objects.create_user(username="cu_outsider", is_staff=True),
            "Researcher",
        )
        self.client.force_login(outsider)
        response = self.client.get(
            reverse("admin:logistics_custodyevent_changelist")
        )
        self.assertEqual(
            list(response.context["cl"].result_list), [box_event]
        )


class StorageLocationPageTest(_AdminSetup):
    """Containers move by action; a location lists what is stored there."""

    def test_laboratory_moves_a_box(self) -> None:
        other_room = _place("RM2")
        lab_user = give_role(
            User.objects.create_user(username="cu_lab", is_staff=True),
            "Researcher",
        )
        lab_user.groups.add(Group.objects.get(name="Laboratory"))
        self.client.force_login(lab_user)
        now = timezone.localtime()
        self.client.post(
            reverse("admin:logistics_storagelocation_changelist"),
            {
                "action": "move_to_storage",
                ACTION_CHECKBOX_NAME: [self.box.pk, self.shelf.pk],
                "_apply_custody": "yes",
                "to_storage": other_room.pk,
                "at_0": now.strftime("%Y-%m-%d"),
                "at_1": now.strftime("%H:%M:%S"),
            },
        )
        self.box.refresh_from_db()
        self.shelf.refresh_from_db()
        self.assertEqual(self.box.parent, other_room)
        self.assertEqual(self.shelf.parent, self.room)

    def test_shipped_box_is_listed_with_its_organisation(self) -> None:
        """Status filter and path name where a box is (#408)."""
        record_custody_event(
            container=self.box, kind=CustodyEvent.SHIPPED, organisation=self.lab
        )
        self.client.force_login(self.reader)
        response = self.client.get(
            reverse("admin:logistics_storagelocation_changelist"),
            {"custody_status": choices.AT_EXTERNAL},
        )
        self.assertEqual(list(response.context["cl"].result_list), [self.box])
        self.assertContains(response, f"{self.box} (at Partner lab)")

    def test_sample_history_links_the_container(self) -> None:
        sample = self.sample()
        record_custody_event(
            sample=sample, kind=CustodyEvent.STORED, to_storage=self.box
        )
        record_custody_event(
            container=self.box, kind=CustodyEvent.SHIPPED, organisation=self.lab
        )
        self.client.force_login(self.reader)
        response = self.client.get(
            reverse("admin:field_data_sample_change", args=[sample.pk])
        )
        box_url = reverse(
            "admin:logistics_storagelocation_change", args=[self.box.pk]
        )
        self.assertContains(response, "With container")
        self.assertContains(response, f'<a href="{box_url}">Label BX</a>', html=True)

    def test_bag_history_links_the_box(self) -> None:
        bag = _place("BG", StorageLocation.BAG, self.box)
        record_custody_event(
            container=self.box, kind=CustodyEvent.SHIPPED, organisation=self.lab
        )
        self.client.force_login(self.reader)
        response = self.client.get(
            reverse("admin:logistics_storagelocation_change", args=[bag.pk])
        )
        box_url = reverse(
            "admin:logistics_storagelocation_change", args=[self.box.pk]
        )
        self.assertContains(response, f'<a href="{box_url}">Label BX</a>', html=True)

    def test_contents_hide_other_projects_samples(self) -> None:
        own = self.sample("OWN")
        other_project = Project.objects.create(
            title="Other", label="OTH01", status="ACTIVE"
        )
        foreign = Sample.objects.create(identifier="FOREIGN", project=other_project)
        for sample in (own, foreign):
            record_custody_event(
                sample=sample, kind=CustodyEvent.STORED, to_storage=self.box
            )
        self.client.force_login(self.member)
        response = self.client.get(
            reverse("admin:logistics_storagelocation_change", args=[self.box.pk])
        )
        self.assertContains(response, "OWN")
        self.assertNotContains(response, "FOREIGN")
        self.assertContains(response, "1 sample(s) of other projects")


class CoreSectionPageTest(_AdminSetup):
    """The core section's page holds its custody history (#467)."""

    section: ClassVar[CoreSection]

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        borehole = Location.objects.create(
            identifier="BH1",
            data_source="internal",
            project=cls.project,
            exposure_type=ExposureType.objects.create(
                main_type="B",
                abbreviation="BH",
                name_ger="Bohrung",
                name_en="Core",
            ),
        )
        cls.section = CoreSection.objects.create(
            location=borehole,
            identifier="1",
            depth_top=Decimal(0),
            depth_bottom=Decimal(100),
        )
        now = timezone.now()
        record_custody_event(
            core_section=cls.section,
            kind=CustodyEvent.STORED,
            to_storage=cls.box,
            at=now - timedelta(days=1),
            note="First shelf space",
        )
        record_custody_event(
            core_section=cls.section,
            kind=CustodyEvent.MOVED,
            to_storage=cls.shelf,
            at=now,
            note="Box was full",
        )

    def page(self) -> Any:  # noqa: ANN401 — Django's test client response is untyped here
        return self.client.get(
            reverse("admin:field_data_coresection_change", args=[self.section.pk])
        )

    def test_history_newest_first(self) -> None:
        self.client.force_login(self.reader)
        response = self.page()
        self.assertEqual(response.status_code, 200)
        page = response.content.decode()
        self.assertLess(page.index("Box was full"), page.index("First shelf"))

    def test_outsider_gets_no_page(self) -> None:
        outsider = give_role(
            User.objects.create_user(username="cu_outsider", is_staff=True),
            "Researcher",
        )
        self.client.force_login(outsider)
        # The scoped queryset hides the section, so the admin treats it as
        # missing and sends the user to the index.
        self.assertRedirects(
            self.page(), reverse("admin:index"), fetch_redirect_response=False
        )
