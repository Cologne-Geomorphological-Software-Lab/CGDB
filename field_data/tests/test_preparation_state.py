"""Tests for the preparation state and the analyses column (#361).

Covers the field and its independence from custody events, the data
migration, the bulk action, the analyses column and filter of the
sample changelist, and the analysis tabs of a sample (#219).
"""

from __future__ import annotations

from importlib import import_module
from typing import ClassVar

from django.apps import apps
from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
from django.contrib.auth.models import User
from django.db import connection
from django.test import RequestFactory, TestCase
from django.test.utils import CaptureQueriesContext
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
from prototype.templatetags.sample_tabs import analysis_breadcrumbs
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
        self.assertRegex(
            response.content.decode(),
            r'class="[^"]*cgdb-warning-chip[^"]*"\s+'
            r'title="Grain size, raw data missing"',
        )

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


class SampleAnalysisPagesTest(_Setup):
    """A sample's analyses: counts on its tabs, links, breadcrumbs (#219)."""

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

    def tab(self, sample: Sample, model_name: str) -> str:
        return reverse(f"admin:field_data_sample_{model_name}", args=[sample.pk])

    def test_tabs_show_counts(self) -> None:
        """A number per analysis tab, a warning with a sign if raw data miss."""
        sample = self.sample()
        GrainSize.objects.create(sample=sample, method="L")
        LuminescenceDating.objects.create(
            sample=sample, raw_data=self.raw_measurement()
        )
        self.client.force_login(self.member)
        page = self.client.get(
            reverse("admin:field_data_sample_change", args=[sample.pk])
        ).content.decode()
        self.assertRegex(
            page,
            rf'href="{self.tab(sample, "grainsize")}"[^>]*>\s*Grain size'
            r'\s*<span class="[^"]*cgdb-warning-chip[^"]*"\s+'
            r'title="raw data missing">\s*<span[^>]*>warning</span>\s*1\s*<',
        )
        self.assertRegex(
            page,
            rf'href="{self.tab(sample, "luminescencedating")}"[^>]*>'
            r'\s*Luminescence dating\s*<span class="[^"]*bg-base-500/8[^"]*"'
            r"\s*>\s*1\s*<",
        )
        self.assertRegex(
            page,
            rf'href="{self.tab(sample, "radiocarbondating")}" '
            r'class="[^"]*text-font-subtle-light',
        )

    def test_list_labels_open_the_sample_tab(self) -> None:
        sample = self.sample()
        GrainSize.objects.create(sample=sample, method="L")
        self.client.force_login(self.member)
        response = self.client.get(
            reverse("admin:field_data_sample_changelist")
        )
        self.assertContains(
            response, f'<a href="{self.tab(sample, "grainsize")}"'
        )

    def test_tab_counts_only_the_sample(self) -> None:
        """The total next to a filtered result is the sample's rows (#219)."""
        sample = self.sample()
        # Two rows: with one, the tab opens the record instead (#417).
        GrainSize.objects.create(sample=sample, method="L")
        GrainSize.objects.create(sample=sample, method="S")
        GrainSize.objects.create(sample=self.sample("other"), method="L")
        self.client.force_login(self.member)
        response = self.client.get(self.tab(sample, "grainsize"))
        self.assertEqual(response.context["cl"].full_result_count, 2)

    def test_breadcrumbs_name_the_sample(self) -> None:
        sample = self.sample("BREAD-1")
        request = RequestFactory().get(self.tab(sample, "grainsize"))
        parts = [
            {"link": reverse("admin:app_list", args=["analysis"]), "title": "Analysis"},
            {"link": reverse("admin:analysis_grainsize_changelist"), "title": "Grain size analyses"},
        ]
        crumbs = analysis_breadcrumbs({"request": request}, parts)
        self.assertEqual(
            [(str(c["title"]), c["link"]) for c in crumbs],
            [
                ("Field data", reverse("admin:app_list", args=["field_data"])),
                ("Samples", reverse("admin:field_data_sample_changelist")),
                (
                    "BREAD-1",
                    reverse("admin:field_data_sample_change", args=[sample.pk]),
                ),
                ("Grain size analyses", self.tab(sample, "grainsize")),
            ],
        )
        self.client.force_login(self.member)
        self.assertContains(
            self.client.get(self.tab(sample, "grainsize")), "BREAD-1"
        )

    def test_breadcrumbs_without_a_sample(self) -> None:
        """A list of all analyses starts at the samples."""
        url = reverse("admin:analysis_grainsize_changelist")
        parts = [
            {"link": reverse("admin:app_list", args=["analysis"]), "title": "Analysis"},
            {"link": url, "title": "Grain size analyses"},
        ]
        crumbs = analysis_breadcrumbs(
            {"request": RequestFactory().get(url)}, parts
        )
        self.assertEqual(
            [c["link"] for c in crumbs],
            [reverse("admin:field_data_sample_changelist"), url],
        )

    def test_list_of_all_rows_names_and_filters_the_sample(self) -> None:
        """Sample column, project filter and sample search (#219)."""
        sample = self.sample()
        GrainSize.objects.create(sample=sample, method="L")
        other = Project.objects.create(title="Other", label="OTH01")
        assign_perm("view_project", self.member, other)
        GrainSize.objects.create(
            sample=Sample.objects.create(identifier="X", project=other),
            method="L",
        )
        self.client.force_login(self.member)
        url = reverse("admin:analysis_grainsize_changelist")
        cl = self.client.get(url).context["cl"]
        self.assertIn("sample", cl.list_display)
        self.assertIn("sample__identifier", cl.search_fields)
        cl = self.client.get(
            url, {"sample__project__id__exact": str(self.project.pk)}
        ).context["cl"]
        self.assertEqual([row.sample for row in cl.result_list], [sample])

    def test_sample_column_costs_no_query_per_row(self) -> None:
        sample = self.sample()
        self.client.force_login(self.member)
        url = reverse("admin:analysis_grainsize_changelist")
        GrainSize.objects.create(sample=sample, method="L")
        with CaptureQueriesContext(connection) as one:
            self.client.get(url)
        for identifier in ("B", "C", "D"):
            GrainSize.objects.create(sample=self.sample(identifier), method="L")
        with CaptureQueriesContext(connection) as four:
            self.client.get(url)
        self.assertEqual(len(four), len(one))

    def test_sample_tab_has_no_filters_or_search(self) -> None:
        sample = self.sample()
        self.client.force_login(self.member)
        cl = self.client.get(self.tab(sample, "radiocarbondating")).context["cl"]
        self.assertFalse(cl.has_filters)
        self.assertEqual(list(cl.search_fields), [])
        self.assertNotIn("sample", cl.list_display)
