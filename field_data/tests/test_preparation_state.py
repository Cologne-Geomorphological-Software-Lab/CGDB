"""Tests for the preparation state and the analyses column (#361).

Covers the field and its independence from custody events, the data
migration, the bulk action, the analyses column and filter of the
sample changelist, and the analysis summary on the sample's page (#219).
"""

from __future__ import annotations

from importlib import import_module
from typing import ClassVar

from django.apps import apps
from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from guardian.shortcuts import assign_perm

from analysis.models import (
    GrainSize,
    LuminescenceDating,
    RawMeasurement,
)
from field_data.analyses import (
    analyses_of,
    analysis_counts,
    annotate_analyses,
)
from field_data.models import Sample
from laboratory.models import Device
from logistics.models import CustodyEvent, StorageLocation
from logistics.services import record_custody_event
from prototype.models import Project, Researcher
from prototype.tests.roles import give_role

_MIGRATION = import_module(
    "field_data.migrations.0021_sample_preparation_state"
)


class _Setup(TestCase):
    """A project with a member who may change it and one who may view it."""

    project: ClassVar[Project]
    member: ClassVar[User]
    reader: ClassVar[User]

    @classmethod
    def setUpTestData(cls) -> None:
        cls.project = Project.objects.create(
            title="Prep", label="PRP01", status="ACTIVE"
        )
        cls.member = give_role(
            User.objects.create_user(username="prep_member", is_staff=True),
            "Researcher",
        )
        for perm in ("view_project", "add_project", "change_project"):
            assign_perm(perm, cls.member, cls.project)
        cls.reader = give_role(
            User.objects.create_user(username="prep_reader", is_staff=True),
            "Researcher",
        )
        assign_perm("view_project", cls.reader, cls.project)

    def sample(self, identifier: str = "S1") -> Sample:
        return Sample.objects.create(identifier=identifier, project=self.project)

    def raw_measurement(self) -> RawMeasurement:
        return RawMeasurement.objects.create(
            project=self.project,
            device=Device.objects.create(name="Reader"),
            researcher=Researcher.objects.create(family_name="Lab"),
        )


class PreparationStateTest(_Setup):
    """A hand-set state, independent of review status and custody."""

    def test_new_sample_is_unprocessed(self) -> None:
        self.assertEqual(self.sample().preparation_state, Sample.UNPROCESSED)

    def test_custody_events_leave_it_alone(self) -> None:
        sample = self.sample()
        sample.preparation_state = Sample.PREPARED
        sample.save()
        room = StorageLocation.objects.create(
            code="RM", kind=StorageLocation.ROOM, label="Room"
        )
        record_custody_event(
            sample=sample, kind=CustodyEvent.STORED, to_storage=room
        )
        record_custody_event(sample=sample, kind=CustodyEvent.CONSUMED)
        sample.refresh_from_db()
        self.assertEqual(sample.preparation_state, Sample.PREPARED)

    def test_migration_marks_measured_samples_prepared(self) -> None:
        by_analysis = self.sample("A")
        by_raw_data = self.sample("R")
        self.sample("U")
        LuminescenceDating.objects.create(sample=by_analysis)
        self.raw_measurement().sample.set([by_raw_data])
        Sample.objects.update(preparation_state=Sample.UNPROCESSED)
        _MIGRATION.mark_measured_samples_prepared(apps, None)
        states = dict(
            Sample.objects.values_list("identifier", "preparation_state")
        )
        self.assertEqual(
            states,
            {
                "A": Sample.PREPARED,
                "R": Sample.PREPARED,
                "U": Sample.UNPROCESSED,
            },
        )


class PreparationActionTest(_Setup):
    """The bulk action sets the state for samples the user may change."""

    def post(self, samples: list[Sample], **data: str) -> None:
        self.client.post(
            reverse("admin:field_data_sample_changelist"),
            {
                "action": "set_preparation_state",
                ACTION_CHECKBOX_NAME: [s.pk for s in samples],
                **data,
            },
        )

    def test_member_sets_the_state(self) -> None:
        first, second = self.sample("A"), self.sample("B")
        self.client.force_login(self.member)
        self.post(
            [first, second],
            _apply_preparation="yes",
            preparation_state=Sample.IN_PREPARATION,
        )
        states = set(
            Sample.objects.values_list("preparation_state", flat=True)
        )
        self.assertEqual(states, {Sample.IN_PREPARATION})
        first.refresh_from_db()
        self.assertEqual(first.updated_by, self.member)

    def test_form_comes_first(self) -> None:
        sample = self.sample()
        self.client.force_login(self.member)
        response = self.client.post(
            reverse("admin:field_data_sample_changelist"),
            {"action": "set_preparation_state", ACTION_CHECKBOX_NAME: [sample.pk]},
        )
        self.assertContains(response, 'name="preparation_state"')
        sample.refresh_from_db()
        self.assertEqual(sample.preparation_state, Sample.UNPROCESSED)

    def test_reader_changes_nothing(self) -> None:
        sample = self.sample()
        self.client.force_login(self.reader)
        self.post(
            [sample],
            _apply_preparation="yes",
            preparation_state=Sample.PREPARED,
        )
        sample.refresh_from_db()
        self.assertEqual(sample.preparation_state, Sample.UNPROCESSED)


class AnalysesColumnTest(_Setup):
    """The changelist shows and filters the analyses of each sample."""

    def test_annotation_lists_types_and_missing_raw_data(self) -> None:
        sample = self.sample()
        GrainSize.objects.create(sample=sample, method="L")
        LuminescenceDating.objects.create(
            sample=sample, raw_data=self.raw_measurement()
        )
        annotated = annotate_analyses(Sample.objects.filter(pk=sample.pk))
        present = {
            analysis.key: raw_missing
            for analysis, raw_missing in analyses_of(annotated.get())
        }
        self.assertEqual(present, {"grainsize": True, "luminescence": False})

    def test_changelist_shows_labels(self) -> None:
        sample = self.sample()
        GrainSize.objects.create(sample=sample, method="L")
        self.client.force_login(self.member)
        response = self.client.get(
            reverse("admin:field_data_sample_changelist")
        )
        self.assertContains(response, "Grain size, raw data missing")

    def test_filter_by_analysis_and_by_none(self) -> None:
        measured = self.sample("M")
        bare = self.sample("B")
        LuminescenceDating.objects.create(sample=measured)
        self.client.force_login(self.member)
        url = reverse("admin:field_data_sample_changelist")
        for value, expected in (
            ("luminescence", [measured]),
            ("none", [bare]),
            ("raw_missing", [measured]),
        ):
            with self.subTest(value=value):
                response = self.client.get(url, {"analysis": value})
                self.assertEqual(
                    list(response.context["cl"].result_list), expected
                )

    def test_filter_by_preparation_state(self) -> None:
        prepared = self.sample("P")
        prepared.preparation_state = Sample.PREPARED
        prepared.save()
        self.sample("U")
        self.client.force_login(self.member)
        response = self.client.get(
            reverse("admin:field_data_sample_changelist"),
            {"preparation_state__exact": Sample.PREPARED},
        )
        self.assertEqual(list(response.context["cl"].result_list), [prepared])


class AnalysisSummaryTest(_Setup):
    """The sample's page counts its rows per analysis type (#219)."""

    def test_counts_and_missing_raw_data(self) -> None:
        sample = self.sample()
        self.sample("other")
        GrainSize.objects.create(sample=sample, method="L")
        GrainSize.objects.create(sample=sample, method="S")
        LuminescenceDating.objects.create(
            sample=sample, raw_data=self.raw_measurement()
        )
        with self.assertNumQueries(1):
            counts = analysis_counts(sample.pk)
        self.assertEqual(
            {analysis.key: (n, raw) for analysis, n, raw in counts if n},
            {"grainsize": (2, True), "luminescence": (1, False)},
        )
        self.assertEqual(len(counts), 7)

    def test_change_page_links_each_type_to_its_tab(self) -> None:
        sample = self.sample()
        GrainSize.objects.create(sample=sample, method="L")
        self.client.force_login(self.member)
        response = self.client.get(
            reverse("admin:field_data_sample_change", args=[sample.pk])
        )
        summary = response.context["analysis_summary"]
        self.assertEqual(
            [(e["label"], e["count"]) for e in summary][:2],
            [("GS", 1), ("OSL", 0)],
        )
        self.assertContains(
            response,
            reverse("admin:field_data_sample_grainsize", args=[sample.pk]),
        )
        self.assertContains(response, 'aria-label="Analyses"')

    def test_no_summary_when_adding(self) -> None:
        self.client.force_login(self.member)
        response = self.client.get(reverse("admin:field_data_sample_add"))
        self.assertNotContains(response, 'aria-label="Analyses"')
