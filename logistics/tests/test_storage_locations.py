"""Tests for the storage location register (#358).

Covers the model rules (code format, no place inside a container, no
cycles, path), who may view and edit in the admin, and the read-only API.
"""

from __future__ import annotations

from typing import Any, ClassVar

from django.contrib.auth.models import Group, User
from django.core.exceptions import ValidationError
from django.db.models import RestrictedError
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from logistics.models import StorageLocation
from prototype.tests.roles import give_role


def _place(
    code: str,
    kind: str = StorageLocation.ROOM,
    parent: StorageLocation | None = None,
    label: str | None = None,
) -> StorageLocation:
    return StorageLocation.objects.create(
        code=code, kind=kind, parent=parent, label=label or code
    )


def _api_client(user: User) -> Any:  # noqa: ANN401 — APIClient's stubs type responses as WSGIRequest
    """Return an API client logged in as *user*."""
    client = APIClient()
    client.force_authenticate(user)
    return client


class CodeTest(TestCase):
    """Codes are short, upper-case and avoid easily confused characters."""

    def test_code_is_upper_cased_and_trimmed(self) -> None:
        location = _place(" bx7 ", kind=StorageLocation.BOX)
        self.assertEqual(location.code, "BX7")

    def test_confusable_characters_are_rejected(self) -> None:
        for code in ("B0X", "SHELF1", "CELL", "BIN"):
            with self.subTest(code=code), self.assertRaises(ValidationError):
                _place(code)

    def test_code_is_unique(self) -> None:
        _place("R2")
        with self.assertRaises(ValidationError):
            _place("r2")


class NestingTest(TestCase):
    """Places hold places and containers; containers hold only containers."""

    def test_place_inside_a_container_is_rejected(self) -> None:
        box = _place("BX", kind=StorageLocation.BOX)
        with self.assertRaises(ValidationError) as ctx:
            _place("SH", kind=StorageLocation.SHELF, parent=box)
        self.assertIn("parent", ctx.exception.message_dict)

    def test_container_inside_a_container_is_accepted(self) -> None:
        tray = _place("TR", kind=StorageLocation.CORE_TRAY)
        bag = _place("BG", kind=StorageLocation.BAG, parent=tray)
        self.assertEqual(bag.parent, tray)

    def test_location_cannot_be_inside_itself(self) -> None:
        room = _place("RM")
        room.parent = room
        with self.assertRaises(ValidationError):
            room.save()

    def test_location_cannot_move_into_its_own_content(self) -> None:
        room = _place("RM")
        shelf = _place("SH", kind=StorageLocation.SHELF, parent=room)
        box = _place("BX", kind=StorageLocation.BOX, parent=shelf)
        room.kind = StorageLocation.BOX
        room.parent = box
        with self.assertRaises(ValidationError):
            room.save()

    def test_location_with_contents_cannot_be_deleted(self) -> None:
        room = _place("RM")
        _place("SH", kind=StorageLocation.SHELF, parent=room)
        with self.assertRaises(RestrictedError):
            room.delete()

    def test_str_is_the_path_from_the_top(self) -> None:
        building = _place("B23", kind=StorageLocation.BUILDING, label="Bldg 13")
        room = _place("CS", parent=building, label="Core store")
        box = _place("BX7", kind=StorageLocation.BOX, parent=room, label="Box 7")
        self.assertEqual(str(box), "Bldg 13 › Core store › Box 7")


class AdminPermissionTest(TestCase):
    """Every role sees the register; the "Laboratory" group edits it."""

    viewer: ClassVar[User]
    lab: ClassVar[User]
    room: ClassVar[StorageLocation]

    @classmethod
    def setUpTestData(cls) -> None:
        cls.viewer = give_role(
            User.objects.create_user(
                username="sl_viewer", password="pw", is_staff=True
            ),
            "Researcher",
        )
        cls.lab = give_role(
            User.objects.create_user(
                username="sl_lab", password="pw", is_staff=True
            ),
            "Researcher",
        )
        cls.lab.groups.add(Group.objects.get(name="Laboratory"))
        cls.room = _place("RM", label="Cold room 2")
        _place(
            "BX",
            kind=StorageLocation.BOX,
            parent=cls.room,
            label="Box 17",
        )

    def test_role_user_sees_the_register_read_only(self) -> None:
        self.client.force_login(self.viewer)
        changelist = self.client.get(
            reverse("admin:logistics_storagelocation_changelist")
        )
        self.assertContains(changelist, "Cold room 2")
        add = self.client.get(reverse("admin:logistics_storagelocation_add"))
        self.assertEqual(add.status_code, 403)
        change = self.client.post(
            reverse(
                "admin:logistics_storagelocation_change", args=[self.room.pk]
            ),
            {"code": "RM", "kind": "room", "label": "Renamed"},
        )
        self.assertEqual(change.status_code, 403)

    def test_laboratory_group_adds_locations(self) -> None:
        self.client.force_login(self.lab)
        response = self.client.post(
            reverse("admin:logistics_storagelocation_add"),
            {
                "code": "fr2",
                "kind": "freezer",
                "label": "Freezer 2",
                "parent": self.room.pk,
                "conditions": "-20 °C",
                "active": "on",
                "children-TOTAL_FORMS": "0",
                "children-INITIAL_FORMS": "0",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(StorageLocation.objects.filter(code="FR2").exists())

    def test_change_page_lists_the_contents(self) -> None:
        self.client.force_login(self.lab)
        response = self.client.get(
            reverse(
                "admin:logistics_storagelocation_change", args=[self.room.pk]
            )
        )
        self.assertContains(response, "Box 17")


class ApiTest(TestCase):
    """The read-only API lists locations with their path."""

    user: ClassVar[User]

    @classmethod
    def setUpTestData(cls) -> None:
        cls.user = give_role(
            User.objects.create_user(username="sl_api", password="pw"),
            "Viewer",
        )
        room = _place("RM", label="Cold room 2")
        _place("BX", kind=StorageLocation.BOX, parent=room, label="Box 17")

    def test_list_shows_the_path(self) -> None:
        client = _api_client(self.user)
        response = client.get(
            "/api/v1/storage-locations/", {"kind": "box"}
        )
        self.assertEqual(response.status_code, 200)
        results = response.json()["results"]
        self.assertEqual(
            [r["path"] for r in results], ["Cold room 2 › Box 17"]
        )

    def test_api_is_read_only_even_for_the_laboratory_group(self) -> None:
        lab = give_role(
            User.objects.create_user(username="sl_api_lab", password="pw"),
            "Researcher",
        )
        lab.groups.add(Group.objects.get(name="Laboratory"))
        client = _api_client(lab)
        response = client.post(
            "/api/v1/storage-locations/",
            {"code": "NW", "kind": "room", "label": "New"},
        )
        self.assertEqual(response.status_code, 405)

    def test_user_without_role_cannot_read(self) -> None:
        client = _api_client(
            User.objects.create_user(username="sl_norole", password="pw")
        )
        response = client.get("/api/v1/storage-locations/")
        self.assertEqual(response.status_code, 403)
