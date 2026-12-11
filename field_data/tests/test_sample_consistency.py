"""Tests for the sample location consistency rules (#357).

Rule numbers follow the issue: K1 layer/location, K3 parent location and
project, K4 parent layer, K5 no cycles, K8 project/location. Covers the
checks in Sample.clean(), the filling in Sample.save(), the reverse locks
(Layer.location, samples with subsamples), the move service, the listing
used by the command and the integrity job, and the admin.
"""

from __future__ import annotations

import json
from io import StringIO
from typing import ClassVar

import pytest
from dagster import DagsterInstance
from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from field_data.consistency import find_violations, move_sample_with_subsamples
from field_data.models import Layer, Location, Sample
from orchestration.dagster_home.maintenance_jobs import integrity_check_job
from orchestration.models import IntegrityIssue, MaintenanceRun
from prototype.models import Project


class _Setup(TestCase):
    """Two locations in one project, one in another, one layer each."""

    project: ClassVar[Project]
    other_project: ClassVar[Project]
    loc_a: ClassVar[Location]
    loc_b: ClassVar[Location]
    loc_other: ClassVar[Location]
    layer_a: ClassVar[Layer]
    layer_a2: ClassVar[Layer]
    layer_b: ClassVar[Layer]

    @classmethod
    def setUpTestData(cls) -> None:
        cls.project = Project.objects.create(
            title="Consistency", label="CON01", status="ACTIVE"
        )
        cls.other_project = Project.objects.create(
            title="Elsewhere", label="CON02", status="ACTIVE"
        )
        cls.loc_a = Location.objects.create(
            identifier="LOC_A", data_source="internal", project=cls.project
        )
        cls.loc_b = Location.objects.create(
            identifier="LOC_B", data_source="internal", project=cls.project
        )
        cls.loc_other = Location.objects.create(
            identifier="LOC_X",
            data_source="internal",
            project=cls.other_project,
        )
        cls.layer_a = Layer.objects.create(location=cls.loc_a, identifier=1)
        cls.layer_a2 = Layer.objects.create(location=cls.loc_a, identifier=2)
        cls.layer_b = Layer.objects.create(location=cls.loc_b, identifier=1)

    def sample(self, identifier: str, **fields: object) -> Sample:
        """Create a sample; location defaults to loc_a."""
        fields.setdefault("location", self.loc_a)
        return Sample.objects.create(identifier=identifier, **fields)


class LayerRuleTest(_Setup):
    """K1: the layer belongs to the sample's location."""

    def test_layer_of_another_location_is_rejected(self) -> None:
        with self.assertRaises(ValidationError) as ctx:
            self.sample("S1", layer=self.layer_b)
        self.assertIn("layer", ctx.exception.message_dict)

    def test_layer_of_the_same_location_is_accepted(self) -> None:
        sample = self.sample("S1", layer=self.layer_a)
        self.assertEqual(sample.layer, self.layer_a)

    def test_empty_location_is_taken_from_the_layer(self) -> None:
        sample = Sample.objects.create(identifier="S1", layer=self.layer_b)
        self.assertEqual(sample.location, self.loc_b)
        self.assertEqual(sample.project, self.project)


class ProjectRuleTest(_Setup):
    """K8: the project is the location's project."""

    def test_project_other_than_the_locations_is_rejected(self) -> None:
        with self.assertRaises(ValidationError) as ctx:
            self.sample("S1", project=self.other_project)
        self.assertIn("project", ctx.exception.message_dict)


class ParentRuleTest(_Setup):
    """K3 and K4: a subsample agrees with its parent."""

    def test_subsample_at_another_location_is_rejected(self) -> None:
        parent = self.sample("P")
        with self.assertRaises(ValidationError) as ctx:
            self.sample("C", location=self.loc_b, parent=parent)
        self.assertIn("location", ctx.exception.message_dict)

    def test_subsample_in_another_project_is_rejected(self) -> None:
        parent = self.sample("P")
        with self.assertRaises(ValidationError) as ctx:
            self.sample("C", location=self.loc_other, parent=parent)
        self.assertIn("project", ctx.exception.message_dict)

    def test_subsample_on_another_layer_is_rejected(self) -> None:
        parent = self.sample("P", layer=self.layer_a)
        with self.assertRaises(ValidationError) as ctx:
            self.sample("C", layer=self.layer_a2, parent=parent)
        self.assertIn("layer", ctx.exception.message_dict)

    def test_empty_fields_are_taken_from_the_parent(self) -> None:
        parent = self.sample("P", layer=self.layer_a)
        child = Sample.objects.create(identifier="C", parent=parent)
        self.assertEqual(child.location, self.loc_a)
        self.assertEqual(child.project, self.project)
        self.assertEqual(child.layer, self.layer_a)

    def test_subsample_may_have_a_layer_when_the_parent_has_none(
        self,
    ) -> None:
        parent = self.sample("P")
        child = self.sample("C", layer=self.layer_a, parent=parent)
        self.assertEqual(child.layer, self.layer_a)


class CycleRuleTest(_Setup):
    """K5: the parent is neither the sample itself nor a descendant."""

    def test_sample_cannot_be_its_own_parent(self) -> None:
        sample = self.sample("S")
        sample.parent = sample
        with self.assertRaises(ValidationError) as ctx:
            sample.save()
        self.assertIn("parent", ctx.exception.message_dict)

    def test_sample_cannot_become_the_child_of_its_grandchild(self) -> None:
        top = self.sample("A")
        middle = self.sample("B", parent=top)
        bottom = self.sample("C", parent=middle)
        top.parent = bottom
        with self.assertRaises(ValidationError) as ctx:
            top.save()
        self.assertIn("parent", ctx.exception.message_dict)


class LayerLocationLockTest(_Setup):
    """A layer cannot move to another location while samples use it."""

    def test_layer_with_samples_cannot_change_location(self) -> None:
        self.sample("S1", layer=self.layer_a)
        self.layer_a.location = self.loc_b
        with self.assertRaises(ValidationError) as ctx:
            self.layer_a.save()
        self.assertIn("S1", str(ctx.exception))

    def test_layer_without_samples_can_change_location(self) -> None:
        self.layer_a2.identifier = 7
        self.layer_a2.location = self.loc_b
        self.layer_a2.save()
        self.layer_a2.refresh_from_db()
        self.assertEqual(self.layer_a2.location, self.loc_b)


class SubsampleLockTest(_Setup):
    """A sample with subsamples cannot change location or layer alone."""

    def test_location_change_names_the_subsamples(self) -> None:
        parent = self.sample("P")
        self.sample("C1", parent=parent)
        parent.location = self.loc_b
        with self.assertRaises(ValidationError) as ctx:
            parent.save()
        self.assertIn("C1", " ".join(ctx.exception.message_dict["location"]))

    def test_layer_change_is_refused(self) -> None:
        parent = self.sample("P", layer=self.layer_a)
        self.sample("C1", parent=parent)
        parent.layer = self.layer_a2
        with self.assertRaises(ValidationError) as ctx:
            parent.save()
        self.assertIn("layer", ctx.exception.message_dict)

    def test_other_fields_still_change(self) -> None:
        parent = self.sample("P")
        self.sample("C1", parent=parent)
        parent.description = "edited"
        parent.save()

    def test_identifier_list_is_cut(self) -> None:
        parent = self.sample("P")
        for n in range(12):
            self.sample(f"C{n:02d}", parent=parent)
        parent.location = self.loc_b
        with self.assertRaises(ValidationError) as ctx:
            parent.save()
        message = ctx.exception.message_dict["location"][0]
        self.assertIn("C09", message)
        self.assertNotIn("C10", message)
        self.assertIn("and more", message)


class MoveWithSubsamplesTest(_Setup):
    """move_sample_with_subsamples() moves a whole tree at once."""

    def test_tree_moves_to_the_new_location_and_layer(self) -> None:
        parent = self.sample("P", layer=self.layer_a)
        child = self.sample("C", parent=parent)
        grandchild = Sample.objects.create(identifier="G", parent=child)

        moved = move_sample_with_subsamples(parent, self.loc_b, self.layer_b)

        self.assertEqual(moved, 3)
        for sample in (parent, child, grandchild):
            sample.refresh_from_db()
            self.assertEqual(sample.location, self.loc_b)
            self.assertEqual(sample.layer, self.layer_b)

    def test_tree_moves_without_a_layer(self) -> None:
        parent = self.sample("P", layer=self.layer_a)
        child = self.sample("C", parent=parent)

        move_sample_with_subsamples(parent, self.loc_b, None)

        child.refresh_from_db()
        self.assertEqual(child.location, self.loc_b)
        self.assertIsNone(child.layer)

    def test_failure_moves_nothing(self) -> None:
        top = self.sample("T")
        middle = self.sample("M", parent=top)
        self.sample("B", parent=middle)
        # M's own parent stays behind, so M at loc_b breaks K3.
        with self.assertRaises(ValidationError):
            move_sample_with_subsamples(middle, self.loc_b, None)
        self.assertFalse(Sample.objects.filter(location=self.loc_b).exists())


class FindViolationsTest(_Setup):
    """find_violations() reports rows that bulk updates left broken."""

    def test_clean_data_has_no_violations(self) -> None:
        parent = self.sample("P", layer=self.layer_a)
        self.sample("C", parent=parent)
        self.assertEqual(list(find_violations()), [])

    def test_every_rule_is_reported(self) -> None:
        k1 = self.sample("K1")
        Sample.objects.filter(pk=k1.pk).update(layer=self.layer_b)
        parent = self.sample("P", layer=self.layer_a)
        k3 = self.sample("K3", parent=parent)
        Sample.objects.filter(pk=k3.pk).update(location=self.loc_b)
        k4 = self.sample("K4", parent=parent)
        Sample.objects.filter(pk=k4.pk).update(layer=self.layer_a2)
        a = self.sample("A")
        b = self.sample("B", parent=a)
        Sample.objects.filter(pk=a.pk).update(parent=b)

        found = {(v.rule, v.identifier) for v in find_violations()}

        self.assertEqual(
            found,
            {
                ("K1", "K1"),
                # K3 sits at loc_b with layer_a from loc_a: K1 as well.
                ("K1", "K3"),
                ("K3", "K3"),
                ("K4", "K4"),
                ("K5", "A"),
                ("K5", "B"),
            },
        )

    def test_command_lists_violations(self) -> None:
        sample = self.sample("BROKEN")
        Sample.objects.filter(pk=sample.pk).update(layer=self.layer_b)
        out = StringIO()
        call_command("list_inconsistent_samples", stdout=out)
        self.assertIn("K1: Sample 'BROKEN'", out.getvalue())
        self.assertIn("1 violation(s)", out.getvalue())

    def test_command_reports_clean_data(self) -> None:
        out = StringIO()
        call_command("list_inconsistent_samples", stdout=out)
        self.assertIn("Every sample is consistent.", out.getvalue())


@pytest.mark.django_db
def test_integrity_job_records_sample_violations(tmp_path) -> None:
    """The integrity check job writes one IntegrityIssue per violation."""
    project = Project.objects.create(title="IJ", label="IJ01", status="ACTIVE")
    loc_a = Location.objects.create(
        identifier="IJ_A", data_source="internal", project=project
    )
    loc_b = Location.objects.create(
        identifier="IJ_B", data_source="internal", project=project
    )
    layer_b = Layer.objects.create(location=loc_b, identifier=1)
    sample = Sample.objects.create(identifier="IJ_S", location=loc_a)
    Sample.objects.filter(pk=sample.pk).update(layer=layer_b)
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

    issue = IntegrityIssue.objects.get(run=run, check_type="sample_consistency")
    assert issue.object_id == sample.pk
    assert issue.description.startswith("K1:")
    data = json.loads(next(tmp_path.glob("integrity_*.json")).read_text())
    assert data["sample_consistency"]["count"] == 1


class SampleAdminConsistencyTest(_Setup):
    """Admin choices and the "Move with subsamples" action."""

    admin_user: ClassVar[User]

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.admin_user = User.objects.create_superuser(
            username="consistency_admin", password="pw"
        )

    def setUp(self) -> None:
        self.client.force_login(self.admin_user)

    def autocomplete(self, field_name: str, referer: str) -> list[str]:
        response = self.client.get(
            reverse("admin:autocomplete"),
            {
                "app_label": "field_data",
                "model_name": "sample",
                "field_name": field_name,
                "term": "",
            },
            HTTP_REFERER=referer,
        )
        self.assertEqual(response.status_code, 200)
        return [item["id"] for item in response.json()["results"]]

    def change_url(self, sample: Sample) -> str:
        return "http://testserver" + reverse(
            "admin:field_data_sample_change", args=[sample.pk]
        )

    def test_layer_choices_are_the_samples_location(self) -> None:
        sample = self.sample("S")
        ids = self.autocomplete("layer", self.change_url(sample))
        self.assertEqual(
            sorted(ids), sorted([str(self.layer_a.pk), str(self.layer_a2.pk)])
        )

    def test_layer_choices_are_unrestricted_on_the_add_form(self) -> None:
        ids = self.autocomplete(
            "layer",
            "http://testserver" + reverse("admin:field_data_sample_add"),
        )
        self.assertIn(str(self.layer_b.pk), ids)

    def test_parent_choices_exclude_other_projects_and_descendants(
        self,
    ) -> None:
        sample = self.sample("S")
        child = self.sample("C", parent=sample)
        sibling = self.sample("SIB")
        foreign = self.sample("F", location=self.loc_other)
        ids = self.autocomplete("parent", self.change_url(sample))
        self.assertIn(str(sibling.pk), ids)
        self.assertNotIn(str(sample.pk), ids)
        self.assertNotIn(str(child.pk), ids)
        self.assertNotIn(str(foreign.pk), ids)

    def test_move_action_moves_the_tree(self) -> None:
        parent = self.sample("P", layer=self.layer_a)
        child = self.sample("C", parent=parent)
        url = reverse("admin:field_data_sample_changelist")

        page = self.client.post(
            url,
            {"action": "move_with_subsamples", ACTION_CHECKBOX_NAME: [parent.pk]},
        )
        self.assertContains(page, "Move with subsamples")

        self.client.post(
            url,
            {
                "action": "move_with_subsamples",
                ACTION_CHECKBOX_NAME: [parent.pk, child.pk],
                "_apply_move": "yes",
                "location": self.loc_b.pk,
                "layer": self.layer_b.pk,
            },
        )
        child.refresh_from_db()
        self.assertEqual(child.location, self.loc_b)
        self.assertEqual(child.layer, self.layer_b)

    def test_move_action_rejects_a_layer_of_another_location(self) -> None:
        parent = self.sample("P")
        response = self.client.post(
            reverse("admin:field_data_sample_changelist"),
            {
                "action": "move_with_subsamples",
                ACTION_CHECKBOX_NAME: [parent.pk],
                "_apply_move": "yes",
                "location": self.loc_b.pk,
                "layer": self.layer_a.pk,
            },
        )
        self.assertContains(response, "does not belong to")
        parent.refresh_from_db()
        self.assertEqual(parent.location, self.loc_a)

    def test_change_form_shows_the_subsample_error(self) -> None:
        parent = self.sample("P")
        self.sample("C1", parent=parent)
        response = self.client.get(
            reverse("admin:field_data_sample_change", args=[parent.pk])
        )
        form = response.context["adminform"].form
        data = {
            name: getattr(form.initial.get(name), "pk", form.initial.get(name))
            for name in form.fields
            if form.initial.get(name) is not None
        }
        data["tags"] = []
        data["location"] = self.loc_b.pk
        response = self.client.post(
            reverse("admin:field_data_sample_change", args=[parent.pk]), data
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Move with subsamples")
        parent.refresh_from_db()
        self.assertEqual(parent.location, self.loc_a)
