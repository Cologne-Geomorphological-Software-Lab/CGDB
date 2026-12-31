"""Import/export round-trip tests for field_data's 6 wired resource classes.

tech debt FD9: none of LocationResource, CountryResource, ProvinceResource,
ExposureTypeResource, SampleTypeResource, or SiteResource had any test
coverage of an actual import/export round-trip - exactly how FD6's bug
(LayerResource referencing a nonexistent field) went unnoticed. Each test
here exports real rows to a tablib.Dataset, deletes the originals, and
re-imports the dataset, asserting the re-import is error-free and recreates
equivalent rows - the same path a maintainer exercises via the admin's
"Export"/"Import" actions.
"""

from typing import TYPE_CHECKING

import tablib
from django.test import TestCase

from field_data.models import (
    Campaign,
    Country,
    ExposureType,
    Location,
    Province,
    SampleType,
    Site,
    StudyArea,
)
from field_data.resources import (
    CountryResource,
    ExposureTypeResource,
    LocationResource,
    ProvinceResource,
    SampleTypeResource,
    SiteResource,
)
from prototype.models import Project

if TYPE_CHECKING:
    _RoundTripBase = TestCase
else:
    _RoundTripBase = object


class _RoundTripMixin(_RoundTripBase):
    """Shared export -> delete -> import round-trip helper."""

    def _round_trip(self, resource_class, queryset):
        resource = resource_class()
        dataset = resource.export(queryset)
        self.assertGreater(len(dataset), 0)

        queryset.model.objects.filter(
            pk__in=list(queryset.values_list("pk", flat=True))
        ).delete()

        result = resource.import_data(dataset, raise_errors=True)
        self.assertFalse(result.has_errors())
        return result


class CountryResourceTest(_RoundTripMixin, TestCase):
    def test_round_trip(self):
        Country.objects.create(name="Testland", iso_code="TST")
        self._round_trip(CountryResource, Country.objects.all())
        self.assertTrue(Country.objects.filter(iso_code="TST").exists())


class ProvinceResourceTest(_RoundTripMixin, TestCase):
    def test_round_trip(self):
        country = Country.objects.create(name="Provinceland", iso_code="PRV")
        Province.objects.create(name="Test Province", country=country)
        self._round_trip(ProvinceResource, Province.objects.all())
        self.assertTrue(Province.objects.filter(name="Test Province").exists())


class ExposureTypeResourceTest(_RoundTripMixin, TestCase):
    def test_round_trip(self):
        ExposureType.objects.create(
            main_type="O",
            abbreviation="OC",
            name_ger="Aufschluss",
            name_en="Outcrop",
        )
        self._round_trip(ExposureTypeResource, ExposureType.objects.all())
        self.assertTrue(
            ExposureType.objects.filter(abbreviation="OC").exists()
        )


class SampleTypeResourceTest(_RoundTripMixin, TestCase):
    def test_round_trip(self):
        SampleType.objects.create(word="Bulk sediment", label="BLK")
        self._round_trip(SampleTypeResource, SampleType.objects.all())
        self.assertTrue(SampleType.objects.filter(label="BLK").exists())


class SiteResourceTest(_RoundTripMixin, TestCase):
    def test_round_trip(self):
        project = Project.objects.create(
            title="Site Resource Project", label="SRP01", status="ACTIVE"
        )
        study_area = StudyArea.objects.create(label="SA_RES01", project=project)
        Site.objects.create(label="SITE_RES01", study_area=study_area)
        self._round_trip(SiteResource, Site.objects.all())
        self.assertTrue(Site.objects.filter(label="SITE_RES01").exists())


class LocationResourceTest(_RoundTripMixin, TestCase):
    def test_round_trip(self):
        project = Project.objects.create(
            title="Location Resource Project", label="LRP01", status="ACTIVE"
        )
        campaign = Campaign.objects.create(label="CAMP_RES01", project=project)
        exposure_type = ExposureType.objects.create(
            main_type="B",
            abbreviation="BH",
            name_ger="Bohrung",
            name_en="Borehole",
        )
        Location.objects.create(
            identifier="LOC_RES01",
            data_source="internal",
            project=project,
            campaign=campaign,
            exposure_type=exposure_type,
            altitude=1200.5,
        )
        self._round_trip(LocationResource, Location.objects.all())
        restored = Location.objects.get(identifier="LOC_RES01")
        self.assertEqual(restored.project, project)
        self.assertEqual(restored.campaign, campaign)
        self.assertEqual(restored.exposure_type, exposure_type)
        self.assertEqual(restored.altitude, 1200.5)


class LocationTypeImportTest(_RoundTripMixin, TestCase):
    """The location_type column of the location import and export (#496)."""

    @classmethod
    def setUpTestData(cls):
        cls.project = Project.objects.create(
            title="Location Type Project", label="LTP01", status="ACTIVE"
        )
        cls.location = Location.objects.create(
            identifier="OBS-1",
            project=cls.project,
            location_type="observation",
            relief_description="Old surface",
        )

    def _import(self, headers, *rows):
        dataset = tablib.Dataset(*rows, headers=headers)
        return LocationResource().import_data(dataset)

    def _assert_imported(self, result):
        self.assertFalse(result.has_errors())
        self.assertFalse(result.has_validation_errors())

    def test_round_trip_keeps_the_type(self):
        self._round_trip(LocationResource, Location.objects.all())
        restored = Location.objects.get(identifier="OBS-1")
        self.assertEqual(restored.location_type, "observation")

    def test_id_and_type_change_only_the_type(self):
        result = self._import(
            ["id", "location_type"], (self.location.pk, "survey_point")
        )
        self._assert_imported(result)
        self.location.refresh_from_db()
        self.assertEqual(self.location.location_type, "survey_point")
        self.assertEqual(self.location.identifier, "OBS-1")
        self.assertEqual(self.location.relief_description, "Old surface")

    def test_unknown_type_names_the_allowed_values(self):
        result = self._import(
            ["id", "location_type"], (self.location.pk, "Observation point")
        )
        (row,) = result.invalid_rows
        (message,) = row.error_dict["location_type"]
        self.assertIn("“Observation point”", message)
        self.assertIn("survey_point, observation", message)
        self.location.refresh_from_db()
        self.assertEqual(self.location.location_type, "observation")

    def test_missing_column_keeps_the_type_or_uses_the_default(self):
        result = self._import(
            ["id", "identifier", "project", "altitude"],
            (self.location.pk, "OBS-1", "LTP01", "1040"),
            ("", "NEW-1", "LTP01", "1050"),
        )
        self._assert_imported(result)
        self.location.refresh_from_db()
        self.assertEqual(self.location.altitude, 1040)
        self.assertEqual(self.location.location_type, "observation")
        new = Location.objects.get(identifier="NEW-1")
        self.assertEqual(new.location_type, "sampling_location")

    def test_empty_cell_keeps_the_type_or_uses_the_default(self):
        result = self._import(
            ["id", "identifier", "project", "location_type"],
            (self.location.pk, "OBS-1", "LTP01", ""),
            ("", "NEW-1", "LTP01", " "),
        )
        self._assert_imported(result)
        self.location.refresh_from_db()
        self.assertEqual(self.location.location_type, "observation")
        new = Location.objects.get(identifier="NEW-1")
        self.assertEqual(new.location_type, "sampling_location")
