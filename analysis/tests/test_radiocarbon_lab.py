"""The lab of a radiocarbon age is an organisation (#407).

Before #407 the lab was one of "Poznań", "Beta Analytics" or "Other". A
new lab needed a code change, and the lab result import stored "Other" for
every lab outside that list.
"""

from __future__ import annotations

from typing import Any, ClassVar

import tablib
from django.contrib.auth.models import User
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from rest_framework.test import APIClient

from analysis.admin import RadiocarbonDatingAdminForm
from analysis.models import RadiocarbonDating
from analysis.resources import RadiocarbonDatingResource
from field_data.models import Sample
from prototype.models import Organisation, Project

_BEFORE = ("analysis", "0020_field_limits")
_AFTER = ("analysis", "0022_remove_radiocarbondating_lab")


def _targets(executor: MigrationExecutor, analysis: tuple[str, str]) -> list[Any]:
    """Every other app at its latest migration, analysis at *analysis*."""
    leaves = executor.loader.graph.leaf_nodes()
    return [node for node in leaves if node[0] != "analysis"] + [analysis]


class LabMigrationTest(TransactionTestCase):
    """0021 points each age at the organisation named like its old lab."""

    def setUp(self) -> None:
        executor = MigrationExecutor(connection)
        before = _targets(executor, _BEFORE)
        executor.migrate(before)
        old_apps = executor.loader.project_state(before).apps
        project = old_apps.get_model("prototype", "Project").objects.create(
            title="Migration", label="MIG01", status="ACTIVE"
        )
        sample = old_apps.get_model("field_data", "Sample").objects.create(
            identifier="S1", project=project
        )
        # An organisation of that name exists already, as a university.
        old_apps.get_model("prototype", "Organisation").objects.create(
            name="Poznań", kind="university"
        )
        dating = old_apps.get_model("analysis", "RadiocarbonDating").objects
        for lab in ("Poznań", "Beta Analytics", "Other"):
            dating.create(sample=sample, lab=lab, lab_id=lab, age=1)
        executor.loader.build_graph()
        executor.migrate(_targets(executor, _AFTER))

    def tearDown(self) -> None:
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())

    def lab_of(self, lab_id: str) -> Organisation | None:
        return RadiocarbonDating.objects.get(lab_id=lab_id).organisation

    def test_existing_organisation_is_used_as_it_is(self) -> None:
        lab = self.lab_of("Poznań")
        assert lab is not None
        self.assertEqual((lab.name, lab.kind), ("Poznań", "university"))
        self.assertEqual(Organisation.objects.filter(name="Poznań").count(), 1)

    def test_missing_organisation_is_created_as_a_lab(self) -> None:
        lab = self.lab_of("Beta Analytics")
        assert lab is not None
        self.assertEqual((lab.name, lab.kind), ("Beta Analytics", "lab"))

    def test_other_becomes_empty(self) -> None:
        self.assertIsNone(self.lab_of("Other"))

    def test_reverse_restores_the_old_labs(self) -> None:
        Organisation.objects.create(name="Mannheim", kind="lab")
        RadiocarbonDating.objects.filter(lab_id="Other").update(
            organisation=Organisation.objects.get(name="Mannheim")
        )
        executor = MigrationExecutor(connection)
        before = _targets(executor, _BEFORE)
        executor.migrate(before)
        old_apps = executor.loader.project_state(before).apps
        dating = old_apps.get_model("analysis", "RadiocarbonDating").objects
        self.assertEqual(
            dict(dating.values_list("lab_id", "lab")),
            {
                "Poznań": "Poznań",
                "Beta Analytics": "Beta Analytics",
                # A lab outside the old list has no name there.
                "Other": "Other",
            },
        )


class _Setup(TestCase):
    poznan: ClassVar[Organisation]
    university: ClassVar[Organisation]
    sample: ClassVar[Sample]

    @classmethod
    def setUpTestData(cls) -> None:
        cls.poznan = Organisation.objects.create(name="Poznań", kind="lab")
        cls.university = Organisation.objects.create(
            name="Mannheim", kind="university"
        )
        project = Project.objects.create(
            title="Labs", label="LAB01", status="ACTIVE"
        )
        cls.sample = Sample.objects.create(identifier="S1", project=project)


class LabChoiceTest(_Setup):
    """The form offers the labs and the lab already set."""

    def choices(self, instance: RadiocarbonDating | None = None) -> set[Any]:
        form = RadiocarbonDatingAdminForm(instance=instance)
        return set(form.fields["organisation"].queryset)  # type: ignore[attr-defined]  # a ModelChoiceField

    def test_new_age_offers_only_labs(self) -> None:
        self.assertEqual(self.choices(), {self.poznan})

    def test_current_lab_of_another_kind_stays(self) -> None:
        dating = RadiocarbonDating.objects.create(
            sample=self.sample, organisation=self.university, lab_id="M-1"
        )
        self.assertEqual(self.choices(dating), {self.poznan, self.university})


class LabApiTest(_Setup):
    """The API returns and filters the lab by name, as before #407."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        RadiocarbonDating.objects.create(
            sample=cls.sample, organisation=cls.poznan, lab_id="Poz-1"
        )
        RadiocarbonDating.objects.create(sample=cls.sample, lab_id="U-1")

    def api(self) -> Any:  # noqa: ANN401 — APIClient's stubs type responses as WSGIRequest
        client = APIClient()
        client.force_authenticate(
            User.objects.create_superuser(username="api_admin")
        )
        return client

    def test_lab_is_the_name_or_null(self) -> None:
        rows = self.api().get("/api/v1/radiocarbon-datings/").json()["results"]
        self.assertEqual(
            {row["lab_id"]: row["lab"] for row in rows},
            {"Poz-1": "Poznań", "U-1": None},
        )

    def test_filter_by_name(self) -> None:
        rows = (
            self.api()
            .get("/api/v1/radiocarbon-datings/", {"lab": "Poznań"})
            .json()["results"]
        )
        self.assertEqual([row["lab_id"] for row in rows], ["Poz-1"])


class LabImportTest(_Setup):
    """The lab column holds the organisation's name."""

    def import_lab(self, lab: str) -> Any:  # noqa: ANN401 — import-export's Result is untyped
        dataset = tablib.Dataset(headers=["sample", "lab", "lab_id"])
        dataset.append(["S1", lab, "X-1"])
        return RadiocarbonDatingResource().import_data(dataset)

    def test_lab_by_name(self) -> None:
        self.assertFalse(self.import_lab("Poznań").has_validation_errors())
        self.assertEqual(RadiocarbonDating.objects.get().organisation, self.poznan)

    def test_empty_lab_is_unknown(self) -> None:
        self.assertFalse(self.import_lab("").has_validation_errors())
        self.assertIsNone(RadiocarbonDating.objects.get().organisation)

    def test_other_is_no_longer_a_lab(self) -> None:
        result = self.import_lab("Other")
        messages = [
            str(message)
            for row in result.invalid_rows
            for errors in row.error_dict.values()
            for message in errors
        ]
        self.assertIn("There is no organisation with name “Other”.", messages)

    def test_export_writes_the_name(self) -> None:
        RadiocarbonDating.objects.create(
            sample=self.sample, organisation=self.poznan, lab_id="X-2"
        )
        self.assertEqual(RadiocarbonDatingResource().export()["lab"], ["Poznań"])
