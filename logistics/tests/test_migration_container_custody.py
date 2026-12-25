"""Tests for the container custody migration (logistics 0006, #408).

Containers with custody events get the status of their latest event;
places and containers without events stay "unknown".
"""

from datetime import timedelta

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.utils import timezone

_BEFORE = [("logistics", "0005_display_names")]
_AFTER = [("logistics", "0006_container_custody")]


class ContainerCustodyMigrationTest(TransactionTestCase):
    """Exercises 0006 via MigrationExecutor."""

    def setUp(self) -> None:
        executor = MigrationExecutor(connection)
        executor.migrate(_BEFORE)
        old_apps = executor.loader.project_state(_BEFORE).apps
        StorageLocation = old_apps.get_model("logistics", "StorageLocation")
        CustodyEvent = old_apps.get_model("logistics", "CustodyEvent")
        Organisation = old_apps.get_model("prototype", "Organisation")

        room = StorageLocation.objects.create(code="RM", kind="room", label="Room")
        moved = StorageLocation.objects.create(code="BA", kind="box", label="Box A")
        shipped = StorageLocation.objects.create(code="BB", kind="box", label="Box B")
        StorageLocation.objects.create(code="BC", kind="box", label="Box C")
        lab = Organisation.objects.create(name="Lab", kind="lab")
        now = timezone.now()
        CustodyEvent.objects.create(
            container=moved, kind="moved", to_storage=room, at=now
        )
        CustodyEvent.objects.create(
            container=shipped, kind="moved", to_storage=room, at=now - timedelta(days=1)
        )
        CustodyEvent.objects.create(
            container=shipped, kind="shipped", organisation=lab, at=now
        )

        executor = MigrationExecutor(connection)
        executor.migrate(_AFTER)
        self.new_apps = executor.loader.project_state(_AFTER).apps

    def tearDown(self) -> None:
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_status_follows_the_latest_event(self) -> None:
        StorageLocation = self.new_apps.get_model("logistics", "StorageLocation")
        status = dict(StorageLocation.objects.values_list("code", "custody_status"))
        self.assertEqual(
            status,
            {
                "RM": "unknown",
                "BA": "in_storage",
                "BB": "at_external",
                "BC": "unknown",
            },
        )
