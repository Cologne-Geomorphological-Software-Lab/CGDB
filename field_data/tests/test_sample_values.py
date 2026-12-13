"""A sample's own values: depth order, weight and their units (#340)."""

from __future__ import annotations

from decimal import Decimal
from io import StringIO
from typing import ClassVar

from django.contrib import admin
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase

from analysis.models import RadiocarbonDating
from field_data.consistency import find_violations
from field_data.models import Location, Sample
from prototype.models import Project


class _Setup(TestCase):
    """One project with one location."""

    project: ClassVar[Project]
    location: ClassVar[Location]

    @classmethod
    def setUpTestData(cls) -> None:
        cls.project = Project.objects.create(
            title="Values", label="VAL01", status="ACTIVE"
        )
        cls.location = Location.objects.create(
            identifier="VAL_LOC", data_source="internal", project=cls.project
        )

    def sample(self, identifier: str, **fields: object) -> Sample:
        return Sample.objects.create(
            identifier=identifier, location=self.location, **fields
        )


class DepthOrderTest(_Setup):
    """V1: the top depth is not below the bottom depth."""

    def test_inverted_depths_are_rejected(self) -> None:
        with self.assertRaises(ValidationError) as ctx:
            self.sample("S1", depth_top=Decimal(50), depth_bottom=Decimal(20))
        self.assertIn("depth_bottom", ctx.exception.message_dict)

    def test_equal_depths_are_accepted(self) -> None:
        """Literature data with only a midpoint enters it twice."""
        sample = self.sample(
            "S1", depth_top=Decimal(35), depth_bottom=Decimal(35)
        )
        self.assertEqual(sample.depth_mid, 35.0)

    def test_one_depth_alone_is_accepted(self) -> None:
        self.sample("S1", depth_top=Decimal(10))


class WeightTest(_Setup):
    """V2: the weight is not negative."""

    def test_negative_weight_is_rejected(self) -> None:
        with self.assertRaises(ValidationError) as ctx:
            self.sample("S1", weight=Decimal("-0.5"))
        self.assertIn("weight", ctx.exception.message_dict)

    def test_zero_weight_is_accepted(self) -> None:
        self.sample("S1", weight=Decimal(0))


class StoredViolationsTest(_Setup):
    """Rows that predate the rules are listed, not hidden."""

    def setUp(self) -> None:
        good = self.sample("GOOD", depth_top=Decimal(10), weight=Decimal(5))
        inverted = self.sample("INV")
        negative = self.sample("NEG")
        # update() skips clean(), as old rows and bulk updates did.
        Sample.objects.filter(pk=inverted.pk).update(
            depth_top=Decimal(80), depth_bottom=Decimal(40)
        )
        Sample.objects.filter(pk=negative.pk).update(weight=Decimal(-3))
        self.good = good

    def test_find_violations_lists_both_rules(self) -> None:
        found = {(v.rule, v.identifier) for v in find_violations()}
        self.assertEqual(found, {("V1", "INV"), ("V2", "NEG")})

    def test_command_lists_them(self) -> None:
        out = StringIO()
        call_command("list_inconsistent_samples", stdout=out)
        self.assertIn("V1: Sample 'INV'", out.getvalue())
        self.assertIn("V2: Sample 'NEG'", out.getvalue())


class UnitsAndFormsTest(TestCase):
    """Units in the labels, and the radiocarbon form's unsaved warning."""

    def test_units_are_in_the_labels(self) -> None:
        labels = {
            name: str(getattr(Sample._meta.get_field(name), "verbose_name", ""))
            for name in ("depth_top", "depth_bottom", "weight")
        }
        self.assertEqual(
            labels,
            {
                "depth_top": "depth top [cm]",
                "depth_bottom": "depth bottom [cm]",
                "weight": "weight [g]",
            },
        )

    def test_radiocarbon_form_warns_about_unsaved_changes(self) -> None:
        model_admin = admin.site.get_model_admin(RadiocarbonDating)
        self.assertTrue(getattr(model_admin, "warn_unsaved_form", False))
