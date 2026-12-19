"""Limits of measurement fields and the grain size fraction sum (#417)."""

from __future__ import annotations

import json

import pytest
import tablib
from dagster import DagsterInstance
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase

from analysis.limits import find_limit_violations, fraction_sum_problem
from analysis.models import (
    CosmogenicNuclideDating,
    GrainSize,
    LuminescenceDating,
    RadiocarbonDating,
)
from analysis.resources import GrainSizeResource
from field_data.models import Sample
from orchestration.dagster_home.maintenance_jobs import integrity_check_job
from orchestration.models import IntegrityIssue, MaintenanceRun
from prototype.models import Project

_FRACTIONS = (
    "clay",
    "fine_silt",
    "medium_silt",
    "coarse_silt",
    "fine_sand",
    "medium_sand",
    "coarse_sand",
    "gravel",
)


def _accepts(model: type, field: str, value: float) -> bool:
    try:
        db_field = model._meta.get_field(field)
        db_field.run_validators(db_field.to_python(value))
    except ValidationError:
        return False
    return True


class FieldLimitTest(SimpleTestCase):
    """Each kind of limit, at its edges."""

    def test_percent_fields_stay_within_0_to_100(self) -> None:
        for model, field in (
            (GrainSize, "clay"),
            (GrainSize, "sample_concentration"),
            (LuminescenceDating, "k_percent"),
        ):
            with self.subTest(field=field):
                self.assertTrue(_accepts(model, field, 0))
                self.assertTrue(_accepts(model, field, 100))
                self.assertFalse(_accepts(model, field, 100.1))
                self.assertFalse(_accepts(model, field, -0.1))

    def test_values_that_may_exceed_100_only_not_negative(self) -> None:
        for field in ("od_percent", "water_content_for_dating"):
            with self.subTest(field=field):
                self.assertTrue(_accepts(LuminescenceDating, field, 150))
                self.assertFalse(_accepts(LuminescenceDating, field, -1))

    def test_g_value_has_no_limit(self) -> None:
        self.assertTrue(_accepts(LuminescenceDating, "g_value", -0.5))

    def test_errors_are_not_negative(self) -> None:
        for model, field in (
            (LuminescenceDating, "age_error"),
            (CosmogenicNuclideDating, "burial_age_error"),
            (RadiocarbonDating, "age_error"),
        ):
            with self.subTest(field=field):
                self.assertTrue(_accepts(model, field, 0))
                self.assertFalse(_accepts(model, field, -0.001))

    def test_shielding_between_0_and_1(self) -> None:
        self.assertTrue(_accepts(CosmogenicNuclideDating, "self_shielding", 1))
        self.assertFalse(
            _accepts(CosmogenicNuclideDating, "self_shielding", 1.01)
        )


class FractionSumTest(SimpleTestCase):
    """100 ± 1 %, checked only when all eight fractions are given."""

    def test_sum_within_tolerance(self) -> None:
        analysis = GrainSize(**dict.fromkeys(_FRACTIONS, 12.5))
        self.assertIsNone(fraction_sum_problem(analysis))
        analysis.clay = 13.4
        self.assertIsNone(fraction_sum_problem(analysis))

    def test_sum_outside_tolerance(self) -> None:
        analysis = GrainSize(**dict.fromkeys(_FRACTIONS, 12.5))
        analysis.clay = 14.0
        self.assertIn("101.5", fraction_sum_problem(analysis) or "")

    def test_incomplete_fractions_are_not_checked(self) -> None:
        self.assertIsNone(fraction_sum_problem(GrainSize(clay=5.0)))


class FractionSumImportTest(TestCase):
    """The table import rejects a row whose fractions miss 100 %."""

    @classmethod
    def setUpTestData(cls) -> None:
        project = Project.objects.create(title="Limits", label="LIM01")
        cls.sample = Sample.objects.create(identifier="LIM_S", project=project)

    def _import(self, clay: float) -> object:
        dataset = tablib.Dataset(headers=["sample", "method", *_FRACTIONS])
        dataset.append([self.sample.identifier, "S", clay, *[12.5] * 7])
        return GrainSizeResource().import_data(dataset, dry_run=True)

    def test_row_with_wrong_sum_is_rejected(self) -> None:
        result = self._import(clay=20.0)
        self.assertTrue(result.has_validation_errors())  # type: ignore[attr-defined]

    def test_row_with_right_sum_passes(self) -> None:
        result = self._import(clay=12.5)
        self.assertFalse(result.has_validation_errors())  # type: ignore[attr-defined]
        self.assertFalse(result.has_errors())  # type: ignore[attr-defined]


class LimitViolationTest(TestCase):
    """Stored values outside the limits are found, others not."""

    @classmethod
    def setUpTestData(cls) -> None:
        project = Project.objects.create(title="Violations", label="VIO01")
        cls.sample = Sample.objects.create(identifier="VIO_S", project=project)

    def test_finds_field_and_sum_violations(self) -> None:
        # objects.create skips the validators, like rows saved before #417.
        dating = LuminescenceDating.objects.create(
            sample=self.sample, k_percent=150, od_percent=150
        )
        analysis = GrainSize.objects.create(
            sample=self.sample, method="S", **dict.fromkeys(_FRACTIONS, 10.0)
        )
        found = {
            (v.model, v.pk, v.description) for v in find_limit_violations()
        }
        self.assertEqual(
            {(model, pk) for model, pk, _ in found},
            {
                ("analysis.LuminescenceDating", dating.pk),
                ("analysis.GrainSize", analysis.pk),
            },
        )
        self.assertTrue(any("K [%] is 150" in d for _, _, d in found))
        self.assertTrue(any("add up to 80.0 %" in d for _, _, d in found))


@pytest.mark.django_db
def test_integrity_job_records_limit_violations(tmp_path) -> None:
    """The integrity check job writes one IntegrityIssue per value."""
    project = Project.objects.create(title="IJL", label="IJL01")
    sample = Sample.objects.create(identifier="IJL_S", project=project)
    dating = RadiocarbonDating.objects.create(
        sample=sample, lab="Other", lab_id="L", age_error=-1
    )
    run = MaintenanceRun.objects.create(job_type="integrity")

    integrity_check_job.execute_in_process(
        run_config={
            "ops": {
                "run_integrity_checks": {
                    "config": {"run_id": run.pk, "output_dir": str(tmp_path)}
                }
            }
        },
        instance=DagsterInstance.ephemeral(),
    )

    issue = IntegrityIssue.objects.get(
        run=run, check_type="measurement_limits"
    )
    assert issue.object_id == dating.pk
    data = json.loads(next(tmp_path.glob("integrity_*.json")).read_text())
    assert data["measurement_limits"]["count"] == 1
