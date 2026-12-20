"""Whether samples were taken is derived from recorded samples (#367).

`Location.sampling` was entered by hand and could disagree with the
samples table. The admin now shows and filters `has_samples`, derived from
the samples, and no longer offers `sampling` on the form.
"""

from __future__ import annotations

from typing import ClassVar

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from field_data.models import Location, Sample
from prototype.models import Project


class SamplesTakenAdminTest(TestCase):
    """The location admin derives "samples taken" from the samples."""

    admin_user: ClassVar[User]
    marked_only: ClassVar[Location]
    recorded: ClassVar[Location]

    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin_user = User.objects.create_superuser(
            username="st_admin", password="pw", email="st@test.com"
        )
        project = Project.objects.create(
            title="Samples taken", label="ST01", status="ACTIVE"
        )
        # Marked by hand, but no sample recorded: derived value is "no".
        cls.marked_only = Location.objects.create(
            identifier="ST-MARKED",
            data_source="internal",
            project=project,
            sampling=True,
        )
        # Not marked by hand, but a sample is recorded: derived value is "yes".
        cls.recorded = Location.objects.create(
            identifier="ST-RECORDED",
            data_source="internal",
            project=project,
            sampling=False,
        )
        Sample.objects.create(identifier="ST-S1", project=project, location=cls.recorded)

    def setUp(self) -> None:
        self.client.force_login(self.admin_user)

    def _changelist(self, **params: str) -> dict[str, bool]:
        response = self.client.get(
            reverse("admin:field_data_location_changelist"), params
        )
        self.assertEqual(response.status_code, 200)
        return {
            location.identifier: location.has_samples
            for location in response.context["cl"].result_list
        }

    def test_list_shows_the_derived_value(self) -> None:
        self.assertEqual(
            self._changelist(), {"ST-MARKED": False, "ST-RECORDED": True}
        )

    def test_list_has_a_samples_taken_column(self) -> None:
        response = self.client.get(reverse("admin:field_data_location_changelist"))
        self.assertContains(response, "Samples taken")

    def test_filter_by_derived_value(self) -> None:
        self.assertEqual(self._changelist(has_samples="yes"), {"ST-RECORDED": True})
        self.assertEqual(self._changelist(has_samples="no"), {"ST-MARKED": False})

    def test_form_no_longer_offers_sampling(self) -> None:
        response = self.client.get(
            reverse("admin:field_data_location_change", args=[self.recorded.pk])
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("sampling", response.context["adminform"].form.fields)
