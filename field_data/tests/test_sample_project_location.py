"""The sample form's project and location fields work together (#270).

The autocomplete used to offer every project the user could see, while
the form accepted only projects the user may add to; picking a view-only
project ended in "Select a valid choice". These tests cover the server
side: what the autocomplete offers, the location filter by project, the
location-to-project lookup the form's script uses, and the messages.
"""

from __future__ import annotations

from typing import ClassVar

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from guardian.shortcuts import assign_perm

from field_data.admin import REFUSED_LOCATION
from field_data.models import Location
from prototype.mixins import REFUSED_PROJECT
from prototype.models import Project
from prototype.tests.roles import give_role


class _Setup(TestCase):
    """One project the editor may add to, one they may only view."""

    addable: ClassVar[Project]
    viewable: ClassVar[Project]
    editor: ClassVar[User]
    addable_location: ClassVar[Location]
    viewable_location: ClassVar[Location]

    @classmethod
    def setUpTestData(cls) -> None:
        cls.addable = Project.objects.create(
            title="Addable", label="SPL01", status="ACTIVE"
        )
        cls.viewable = Project.objects.create(
            title="Viewable", label="SPL02", status="ACTIVE"
        )
        cls.editor = User.objects.create_user(
            username="spl_editor", password="pw", is_staff=True
        )
        give_role(cls.editor)
        for perm in ("view_project", "add_project"):
            assign_perm(perm, cls.editor, cls.addable)
        assign_perm("view_project", cls.editor, cls.viewable)
        cls.addable_location = Location.objects.create(
            identifier="SPL_LOC_ADD", data_source="internal", project=cls.addable
        )
        cls.viewable_location = Location.objects.create(
            identifier="SPL_LOC_VIEW",
            data_source="internal",
            project=cls.viewable,
        )

    def setUp(self) -> None:
        self.client.force_login(self.editor)

    def _autocomplete(self, field_name: str, **extra: str) -> list[str]:
        """The ids the sample form's autocomplete offers for *field_name*."""
        response = self.client.get(
            reverse("admin:autocomplete"),
            {
                "app_label": "field_data",
                "model_name": "sample",
                "field_name": field_name,
                "term": "",
                **extra,
            },
        )
        self.assertEqual(response.status_code, 200)
        return [row["id"] for row in response.json()["results"]]


class AutocompleteOffersWhatTheFormAcceptsTest(_Setup):
    """The autocomplete offers exactly the choices the form takes."""

    def test_project_list_leaves_out_view_only_projects(self) -> None:
        self.assertEqual(
            self._autocomplete("project"), [str(self.addable.pk)]
        )

    def test_location_list_leaves_out_view_only_locations(self) -> None:
        self.assertEqual(
            self._autocomplete("location"), [str(self.addable_location.pk)]
        )

    def test_project_list_elsewhere_is_unchanged(self) -> None:
        """The project list page still shows view-only projects."""
        response = self.client.get(
            reverse("admin:prototype_project_changelist")
        )
        self.assertContains(response, "Viewable")


class LocationFollowsProjectTest(_Setup):
    """The location list offers only locations of the chosen project."""

    other_location: ClassVar[Location]

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        second = Project.objects.create(
            title="Second", label="SPL03", status="ACTIVE"
        )
        for perm in ("view_project", "add_project"):
            assign_perm(perm, cls.editor, second)
        cls.other_location = Location.objects.create(
            identifier="SPL_LOC_OTHER", data_source="internal", project=second
        )

    def test_without_project_all_addable_locations_are_offered(self) -> None:
        self.assertEqual(
            set(self._autocomplete("location")),
            {str(self.addable_location.pk), str(self.other_location.pk)},
        )

    def test_chosen_project_narrows_the_list(self) -> None:
        self.assertEqual(
            self._autocomplete("location", project=str(self.addable.pk)),
            [str(self.addable_location.pk)],
        )

    def test_project_param_is_ignored_for_other_fields(self) -> None:
        """Only the sample's location field is filtered by project."""
        response = self.client.get(
            reverse("admin:autocomplete"),
            {
                "app_label": "field_data",
                "model_name": "layer",
                "field_name": "location",
                "term": "",
                "project": str(self.addable.pk),
            },
        )
        self.assertEqual(response.status_code, 200)
        ids = {row["id"] for row in response.json()["results"]}
        self.assertIn(str(self.other_location.pk), ids)


class LocationProjectViewTest(_Setup):
    """The lookup the form's script uses to fill in the project."""

    def _url(self, location: Location) -> str:
        return reverse(
            "admin:field_data_sample_location_project", args=[location.pk]
        )

    def test_returns_the_project_of_a_location(self) -> None:
        response = self.client.get(self._url(self.addable_location))
        self.assertEqual(
            response.json(),
            {"id": self.addable.pk, "text": str(self.addable)},
        )

    def test_hidden_location_is_not_found(self) -> None:
        hidden = Project.objects.create(
            title="Hidden", label="SPL04", status="ACTIVE"
        )
        location = Location.objects.create(
            identifier="SPL_LOC_HIDDEN", data_source="internal", project=hidden
        )
        response = self.client.get(self._url(location))
        self.assertEqual(response.status_code, 404)

    def test_needs_login(self) -> None:
        self.client.logout()
        response = self.client.get(self._url(self.addable_location))
        self.assertEqual(response.status_code, 302)


class RefusedChoiceMessageTest(_Setup):
    """A refused project or location says why."""

    def test_view_only_project_and_location_explain_the_refusal(self) -> None:
        response = self.client.post(
            reverse("admin:field_data_sample_add"),
            {
                "identifier": "SPL_S1",
                "project": self.viewable.pk,
                "location": self.viewable_location.pk,
                "_save": "Save",
            },
        )
        self.assertEqual(response.status_code, 200)
        errors = response.context["adminform"].form.errors
        self.assertEqual(errors["project"], [REFUSED_PROJECT])
        self.assertEqual(errors["location"], [REFUSED_LOCATION])
