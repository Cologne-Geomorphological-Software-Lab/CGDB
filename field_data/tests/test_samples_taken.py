"""Whether samples were taken is derived from recorded samples (#367).

`Location.sampling` was entered by hand and could disagree with the
samples table. The admin now shows and filters `has_samples`, derived from
the samples, and no longer offers `sampling` on the form. The API returns
`has_samples` and keeps `sampling` as a deprecated alias with the same value.
The table export writes the derived value; the import ignores the column and
the admin warns about it.
"""

from __future__ import annotations

import io
from typing import Any, ClassVar

import tablib
from django.contrib.auth.models import User
from django.contrib.messages import constants as message_levels
from django.contrib.messages import get_messages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook
from rest_framework.test import APIClient

from field_data.models import Location, Sample
from field_data.resources import LocationResource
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


class SamplesTakenImportExportTest(TestCase):
    """The table export derives sampling; the import ignores the column."""

    admin_user: ClassVar[User]
    marked_only: ClassVar[Location]
    recorded: ClassVar[Location]

    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin_user = User.objects.create_superuser(
            username="st_imp", password="pw", email="st-imp@test.com"
        )
        project = Project.objects.create(
            title="Samples taken import", label="STI01", status="ACTIVE"
        )
        cls.marked_only = Location.objects.create(
            identifier="STI-MARKED",
            data_source="internal",
            project=project,
            sampling=True,
        )
        cls.recorded = Location.objects.create(
            identifier="STI-RECORDED",
            data_source="internal",
            project=project,
            sampling=False,
        )
        Sample.objects.create(identifier="STI-S1", project=project, location=cls.recorded)

    def _upload(self, content: str) -> Any:  # noqa: ANN401  # test client response
        """Upload a CSV and confirm the import; return the confirm response."""
        self.client.force_login(self.admin_user)
        url = reverse("admin:field_data_location_import")
        choices = self.client.get(url).context["form"].fields["format"].choices
        value = next(v for v, label in choices if label == "csv")
        preview = self.client.post(
            url,
            {
                "format": value,
                "import_file": SimpleUploadedFile("data.csv", content.encode()),
            },
        )
        form = preview.context["confirm_form"]
        return self.client.post(
            reverse("admin:field_data_location_process_import"),
            dict(form.initial),
        )

    def test_export_writes_the_derived_value(self) -> None:
        dataset = LocationResource().export()
        exported = dict(zip(dataset["identifier"], dataset["sampling"], strict=True))
        self.assertEqual(exported, {"STI-MARKED": False, "STI-RECORDED": True})
        headers = dataset.headers or []
        self.assertEqual(
            headers[headers.index("sampling") - 1], "relief_description"
        )

    def test_import_ignores_the_column(self) -> None:
        dataset = tablib.Dataset(
            headers=["id", "identifier", "project", "sampling"]
        )
        dataset.append([self.marked_only.pk, "STI-MARKED", "STI01", "0"])
        dataset.append(["", "STI-NEW", "STI01", "1"])
        result = LocationResource().import_data(dataset, user=self.admin_user)
        self.assertFalse(result.has_errors())
        self.assertFalse(result.has_validation_errors())
        self.marked_only.refresh_from_db()
        self.assertTrue(self.marked_only.sampling)
        self.assertFalse(Location.objects.get(identifier="STI-NEW").sampling)

    def test_template_leaves_out_the_column(self) -> None:
        self.client.force_login(self.admin_user)
        response = self.client.get(
            reverse("admin:field_data_location_import_template")
        )
        workbook = load_workbook(io.BytesIO(response.content))
        self.assertNotIn("sampling", [c.value for c in workbook["data"][1]])

    def test_admin_import_warns_once_about_the_column(self) -> None:
        response = self._upload("identifier,project,sampling\nSTI-ADMIN,STI01,1\n")
        self.assertEqual(response.status_code, 302)
        warnings = [
            str(m)
            for m in get_messages(response.wsgi_request)
            if m.level == message_levels.WARNING
        ]
        self.assertEqual(
            warnings,
            [
                'The column "sampling" was ignored. Whether samples were'
                " taken now follows from the recorded samples; the column"
                " will be removed in 3.0.0."
            ],
        )
        self.assertFalse(Location.objects.get(identifier="STI-ADMIN").sampling)

    def test_admin_import_without_the_column_does_not_warn(self) -> None:
        response = self._upload("identifier,project\nSTI-PLAIN,STI01\n")
        self.assertEqual(response.status_code, 302)
        levels = [m.level for m in get_messages(response.wsgi_request)]
        self.assertNotIn(message_levels.WARNING, levels)


def _properties_of(schema: dict[str, Any]) -> dict[str, Any]:
    """The properties of a component, also inside a GeoJSON feature."""
    properties: dict[str, Any] = dict(schema.get("properties", {}))
    nested = properties.get("properties", {})
    if isinstance(nested, dict):
        properties.update(nested.get("properties", {}))
    for part in schema.get("allOf", []):
        properties.update(_properties_of(part))
    return properties
