"""Whether samples were taken is derived from recorded samples (#367).

`Location.sampling` was entered by hand and could disagree with the
samples table. The admin now shows and filters `has_samples`, derived from
the samples, and no longer offers `sampling` on the form. The API returns
`has_samples` and keeps `sampling` as a deprecated alias with the same value.
"""

from __future__ import annotations

from typing import Any, ClassVar

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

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


class SamplesTakenApiTest(TestCase):
    """The location API returns and filters the derived value."""

    admin_user: ClassVar[User]
    marked_only: ClassVar[Location]
    recorded: ClassVar[Location]
    api: Any  # APIClient's stubs type responses as WSGIRequest

    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin_user = User.objects.create_superuser(
            username="st_api", password="pw", email="sta@test.com"
        )
        project = Project.objects.create(
            title="Samples taken API", label="ST02", status="ACTIVE"
        )
        cls.marked_only = Location.objects.create(
            identifier="STA-MARKED",
            data_source="internal",
            project=project,
            sampling=True,
        )
        cls.recorded = Location.objects.create(
            identifier="STA-RECORDED",
            data_source="internal",
            project=project,
            sampling=False,
        )
        Sample.objects.create(
            identifier="STA-S1", project=project, location=cls.recorded
        )

    def setUp(self) -> None:
        self.api = APIClient()
        self.api.force_authenticate(self.admin_user)

    def _properties(self, **params: str) -> dict[str, dict[str, Any]]:
        response = self.api.get("/api/v1/locations/", params)
        self.assertEqual(response.status_code, 200)
        return {
            feature["properties"]["identifier"]: feature["properties"]
            for feature in response.json()["features"]
        }

    def test_response_has_samples_and_the_alias(self) -> None:
        properties = self._properties()
        for identifier, expected in (("STA-MARKED", False), ("STA-RECORDED", True)):
            with self.subTest(identifier=identifier):
                self.assertIs(properties[identifier]["has_samples"], expected)
                self.assertIs(properties[identifier]["sampling"], expected)

    def test_both_filters_use_the_derived_value(self) -> None:
        for param in ("has_samples", "sampling"):
            with self.subTest(param=param):
                self.assertEqual(
                    set(self._properties(**{param: "true"})), {"STA-RECORDED"}
                )
                self.assertEqual(
                    set(self._properties(**{param: "false"})), {"STA-MARKED"}
                )

    def test_sampling_sent_by_a_client_is_ignored(self) -> None:
        response = self.api.patch(
            f"/api/v1/locations/{self.recorded.pk}/",
            # The write serializer needs `location`; PATCH without it fails
            # (reported separately, not part of #367).
            {
                "location": {"type": "Point", "coordinates": [7.0, 51.0]},
                "sampling": True,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.recorded.refresh_from_db()
        self.assertFalse(self.recorded.sampling)

    def test_schema_marks_sampling_deprecated(self) -> None:
        self.client.force_login(self.admin_user)
        response = self.client.get("/api/v1/schema/", {"format": "json"})
        self.assertEqual(response.status_code, 200)
        schemas = response.json()["components"]["schemas"]
        deprecated = {
            name: props["sampling"].get("deprecated", False)
            for name, schema in schemas.items()
            if "has_samples" in (props := _properties_of(schema))
            and "sampling" in props
        }
        self.assertTrue(deprecated)
        self.assertTrue(all(deprecated.values()), deprecated)


def _properties_of(schema: dict[str, Any]) -> dict[str, Any]:
    """The properties of a component, also inside a GeoJSON feature."""
    properties: dict[str, Any] = dict(schema.get("properties", {}))
    nested = properties.get("properties", {})
    if isinstance(nested, dict):
        properties.update(nested.get("properties", {}))
    for part in schema.get("allOf", []):
        properties.update(_properties_of(part))
    return properties
