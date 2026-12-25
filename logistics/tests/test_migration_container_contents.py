"""Tests for the migration that brings container contents in line (0007, #408).

A box shipped before #408 left its samples "in storage". The migration
repeats the latest event of each container that is away for what was in
it at the time, also inside a bag, and leaves alone what was taken out
afterwards, came in later or was consumed.
"""

from datetime import datetime, timedelta
from typing import Any

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.utils import timezone

_BEFORE = [("logistics", "0006_container_custody")]
_AFTER = [("logistics", "0007_container_contents_custody")]


class ContainerContentsMigrationTest(TransactionTestCase):
    """Exercises 0007 via MigrationExecutor."""

    def setUp(self) -> None:
        executor = MigrationExecutor(connection)
        executor.migrate(_BEFORE)
        old_apps = executor.loader.project_state(_BEFORE).apps
        place = old_apps.get_model("logistics", "StorageLocation").objects
        events = old_apps.get_model("logistics", "CustodyEvent").objects
        project = old_apps.get_model("prototype", "Project").objects.create(
            title="Migration", label="MIG01", status="ACTIVE"
        )
        sample = old_apps.get_model("field_data", "Sample").objects
        lab = old_apps.get_model("prototype", "Organisation").objects.create(
            name="Lab", kind="lab"
        )
        now = timezone.now()
        day = timedelta(days=1)

        room = place.create(code="RM", kind="room", label="Room")
        box = place.create(code="BX", kind="box", label="Box", parent=room)
        bag = place.create(code="BG", kind="bag", label="Bag", parent=box)
        still_box = place.create(code="BS", kind="box", label="Still", parent=room)

        def stored(identifier: str, where: Any, at: datetime) -> Any:  # noqa: ANN401  # historical model
            obj = sample.create(identifier=identifier, project=project)
            events.create(sample=obj, kind="stored", to_storage=where, at=at)
            obj.current_storage = where
            obj.custody_status = "in_storage"
            obj.save()
            return obj

        stored("IN_BOX", box, now - 3 * day)
        stored("IN_BAG", bag, now - 3 * day)
        stored("AT_HOME", still_box, now - 3 * day)
        moved_out = stored("OUT", box, now - 3 * day)
        events.create(sample=moved_out, kind="moved", to_storage=room, at=now - day)
        moved_out.current_storage = room
        moved_out.save()
        stored("LATER", box, now - day)
        used = stored("USED", box, now - 3 * day)
        events.create(sample=used, kind="consumed", at=now - 1.5 * day)
        used.current_storage = None
        used.custody_status = "consumed"
        used.save()

        events.create(container=box, kind="moved", to_storage=room, at=now - 4 * day)
        self.shipped = events.create(
            container=box, kind="shipped", organisation=lab, at=now - 2 * day
        )
        box.custody_status = "at_external"
        box.save()
        events.create(
            container=still_box, kind="moved", to_storage=room, at=now - 2 * day
        )

        executor = MigrationExecutor(connection)
        executor.migrate(_AFTER)
        self.new_apps = executor.loader.project_state(_AFTER).apps

    def tearDown(self) -> None:
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())

    def _state(self) -> dict[str, tuple[str, str | None]]:
        sample = self.new_apps.get_model("field_data", "Sample")
        return {
            obj.identifier: (
                obj.custody_status,
                obj.current_storage.code if obj.current_storage else None,
            )
            for obj in sample.objects.select_related("current_storage")
        }

    def test_contents_of_the_shipped_box_follow_it(self) -> None:
        self.assertEqual(
            self._state(),
            {
                "IN_BOX": ("at_external", "BX"),
                "IN_BAG": ("at_external", "BG"),
                "AT_HOME": ("in_storage", "BS"),
                "OUT": ("in_storage", "RM"),
                "LATER": ("in_storage", "BX"),
                "USED": ("consumed", None),
            },
        )

    def test_bag_follows_and_keeps_its_place(self) -> None:
        place = self.new_apps.get_model("logistics", "StorageLocation")
        bag = place.objects.get(code="BG")
        self.assertEqual(bag.custody_status, "at_external")
        self.assertEqual(bag.parent.code, "BX")

    def test_repeated_events_link_the_container_event(self) -> None:
        events = self.new_apps.get_model("logistics", "CustodyEvent").objects
        bag_event = events.get(container__code="BG")
        self.assertEqual(bag_event.via_id, self.shipped.pk)
        self.assertEqual(bag_event.to_storage.code, "BX")
        in_bag = events.get(sample__identifier="IN_BAG", via__isnull=False)
        self.assertEqual(in_bag.via_id, bag_event.pk)
        self.assertEqual(in_bag.kind, "shipped")
        self.assertEqual(in_bag.at, self.shipped.at)
        # The moved-out sample gets the shipment in its history only.
        self.assertTrue(
            events.filter(sample__identifier="OUT", via__isnull=False).exists()
        )
        self.assertFalse(
            events.filter(
                sample__identifier__in=["LATER", "USED", "AT_HOME"],
                via__isnull=False,
            ).exists()
        )
