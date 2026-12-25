"""The lab of a cosmogenic nuclide dating is an organisation (#463).

Before #463 a cosmogenic nuclide dating had a lab number but no lab, although
these samples are usually measured at an external AMS lab.
"""

from __future__ import annotations

from typing import Any, ClassVar

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from analysis.admin import CosmogenicNuclideDatingAdminForm
from analysis.models import CosmogenicNuclideDating
from analysis.resources import CosmogenicNuclideDatingResource
from field_data.models import Sample
from prototype.models import Organisation, Project


class _Setup(TestCase):
    ams: ClassVar[Organisation]
    university: ClassVar[Organisation]
    sample: ClassVar[Sample]

    @classmethod
    def setUpTestData(cls) -> None:
        cls.ams = Organisation.objects.create(name="CologneAMS", kind="lab")
        cls.university = Organisation.objects.create(
            name="Mannheim", kind="university"
        )
        project = Project.objects.create(
            title="Labs", label="LAB01", status="ACTIVE"
        )
        cls.sample = Sample.objects.create(identifier="S1", project=project)


class LabChoiceTest(_Setup):
    """The form offers the labs and the lab already set."""

    def choices(
        self, instance: CosmogenicNuclideDating | None = None
    ) -> set[Any]:
        form = CosmogenicNuclideDatingAdminForm(instance=instance)
        return set(form.fields["organisation"].queryset)  # type: ignore[attr-defined]  # a ModelChoiceField

    def test_new_dating_offers_only_labs(self) -> None:
        self.assertEqual(self.choices(), {self.ams})

    def test_current_lab_of_another_kind_stays(self) -> None:
        dating = CosmogenicNuclideDating.objects.create(
            sample=self.sample, organisation=self.university, lab_id="M-1"
        )
        self.assertEqual(self.choices(dating), {self.ams, self.university})


class LabListTest(_Setup):
    """The list shows the lab and filters by it."""

    def test_list_filters_by_lab(self) -> None:
        CosmogenicNuclideDating.objects.create(
            sample=self.sample, organisation=self.ams, lab_id="AMS-1"
        )
        CosmogenicNuclideDating.objects.create(sample=self.sample, lab_id="U-1")
        self.client.force_login(
            User.objects.create_superuser(username="list_admin")
        )
        response = self.client.get(
            reverse("admin:analysis_cosmogenicnuclidedating_changelist"),
            {"organisation__id__exact": self.ams.pk},
        )
        self.assertEqual(
            [dating.lab_id for dating in response.context["cl"].result_list],
            ["AMS-1"],
        )
        self.assertContains(response, "CologneAMS")


class LabApiTest(_Setup):
    """The API returns the lab's name, not the organisation's id."""

    def api(self) -> Any:  # noqa: ANN401 — APIClient's stubs type responses as WSGIRequest
        client = APIClient()
        client.force_authenticate(
            User.objects.create_superuser(username="api_admin")
        )
        return client

    def test_lab_is_the_name_or_null(self) -> None:
        CosmogenicNuclideDating.objects.create(
            sample=self.sample, organisation=self.ams, lab_id="AMS-1"
        )
        CosmogenicNuclideDating.objects.create(sample=self.sample, lab_id="U-1")
        rows = (
            self.api()
            .get("/api/v1/cosmogenic-nuclide-datings/")
            .json()["results"]
        )
        self.assertEqual(
            {row["lab_id"]: row["lab"] for row in rows},
            {"AMS-1": "CologneAMS", "U-1": None},
        )
        self.assertNotIn("organisation", rows[0])


class LabExportTest(_Setup):
    """The export's lab column holds the organisation's name."""

    def test_export_writes_the_name(self) -> None:
        CosmogenicNuclideDating.objects.create(
            sample=self.sample, organisation=self.ams, lab_id="AMS-1"
        )
        dataset = CosmogenicNuclideDatingResource().export()
        self.assertEqual(dataset["lab"], ["CologneAMS"])
        self.assertNotIn("organisation", dataset.headers)
