"""Measurements of a sample that has a project but no location (#338).

Such samples are valid, but the admin, the table import and the dashboard
resolved a measurement's project through the sample's location and so never
found one. Project members could not add measurements to these samples, and
existing ones were hidden from them.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import tablib
from django.contrib import admin
from django.contrib.auth.models import User
from django.test import RequestFactory, TestCase
from django.urls import reverse
from guardian.shortcuts import assign_perm

from analysis.admin import PollenCountInline
from analysis.models import (
    Counting,
    CosmogenicNuclideDating,
    GenericMeasurement,
    GrainSize,
    LuminescenceDating,
    MicroXRFMeasurement,
    RadiocarbonDating,
    RawMeasurement,
)
from analysis.resources import RadiocarbonDatingResource
from field_data.models import Sample
from laboratory.models import Device
from prototype.models import Project, Researcher
from prototype.tests.roles import give_role
from prototype.dashboard import overview

_SAMPLE_MEASUREMENTS = (
    Counting,
    CosmogenicNuclideDating,
    GenericMeasurement,
    GrainSize,
    LuminescenceDating,
    MicroXRFMeasurement,
    RadiocarbonDating,
)


class SampleWithoutLocationTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.project = Project.objects.create(title="Own", label="SWO")
        cls.other_project = Project.objects.create(title="Other", label="SWX")
        cls.sample = Sample.objects.create(
            identifier="NO-LOCATION", project=cls.project
        )
        cls.other_sample = Sample.objects.create(
            identifier="FOREIGN", project=cls.other_project
        )
        cls.member = cls._member("swl_member", "view", "add", "change")
        cls.viewer = cls._member("swl_viewer", "view")

    @classmethod
    def _member(cls, username, *actions):
        user = give_role(
            User.objects.create_user(username=username, is_staff=True)
        )
        for action in actions:
            assign_perm(f"{action}_project", user, cls.project)
        return user

    def _request(self, user) -> Any:
        request = RequestFactory().get("/")
        request.user = user
        request.resolver_match = None
        return request

    def _offered_samples(self, model, request):
        form: Any = admin.site._registry[model].get_form(request)
        return list(form.base_fields["sample"].queryset)

    def _dating(self, sample):
        return RadiocarbonDating.objects.create(
            sample=sample, lab="Other", lab_id=f"L-{sample.identifier}", age=1
        )

    def _post_dating(self, sample):
        return self.client.post(
            reverse(
                "admin:field_data_sample_radiocarbondating_add",
                args=[self.sample.pk],
            ),
            {
                "sample": sample.pk,
                "lab": "Other",
                "lab_id": "L-1",
                "age": "1.5",
                "data_quality": "pending",
            },
        )

    def test_every_measurement_form_accepts_only_samples_of_own_projects(self):
        request = self._request(self.member)
        for model in _SAMPLE_MEASUREMENTS:
            with self.subTest(model=model.__name__):
                self.assertEqual(
                    self._offered_samples(model, request), [self.sample]
                )

    def test_view_only_member_is_offered_no_sample(self):
        request = self._request(self.viewer)
        self.assertEqual(self._offered_samples(RadiocarbonDating, request), [])

    def test_member_can_add_a_measurement(self):
        self.client.force_login(self.member)
        self.assertEqual(self._post_dating(self.sample).status_code, 302)
        self.assertEqual(RadiocarbonDating.objects.get().sample, self.sample)

    def test_posted_sample_cannot_replace_the_tab_sample(self):
        """The sample comes from the tab's URL, not from the form (#409)."""
        self.client.force_login(self.member)
        self.assertEqual(self._post_dating(self.other_sample).status_code, 302)
        self.assertEqual(RadiocarbonDating.objects.get().sample, self.sample)

    def test_tab_of_another_projects_sample_cannot_add(self):
        self.client.force_login(self.member)
        response = self.client.get(
            reverse(
                "admin:field_data_sample_radiocarbondating_add",
                args=[self.other_sample.pk],
            )
        )
        self.assertIn(response.status_code, (403, 404))
        self.assertFalse(RadiocarbonDating.objects.exists())

    def test_list_and_object_permissions_follow_the_sample_project(self):
        own = self._dating(self.sample)
        foreign = self._dating(self.other_sample)
        dating_admin = admin.site._registry[RadiocarbonDating]
        member = self._request(self.member)
        viewer = self._request(self.viewer)

        self.assertEqual(list(dating_admin.get_queryset(member)), [own])
        self.assertTrue(dating_admin.has_change_permission(member, own))
        self.assertFalse(dating_admin.has_view_permission(member, foreign))
        self.assertTrue(dating_admin.has_view_permission(viewer, own))
        # Without a resolvable project the role alone used to decide.
        self.assertFalse(dating_admin.has_change_permission(viewer, own))

    def test_inline_rows_follow_the_sample_project(self):
        counting = Counting.objects.create(sample=self.sample)
        inline = PollenCountInline(Counting, admin.site)
        self.assertTrue(
            inline.has_add_permission(self._request(self.member), counting)
        )
        self.assertFalse(
            inline.has_add_permission(self._request(self.viewer), counting)
        )

    def test_table_import_follows_the_sample_project(self):
        def errors(sample, user):
            row = (sample.identifier, "Other", "L-2", "2.5", "pending", "")
            result = RadiocarbonDatingResource().import_data(
                tablib.Dataset(
                    row,
                    headers=[
                        "sample",
                        "lab",
                        "lab_id",
                        "age",
                        "data_quality",
                        "quality_note",
                    ],
                ),
                user=user,
            )
            # A sample the user may not see is not found (a cell error);
            # one the user may see but not add to is refused (a row error).
            return result.has_errors() or result.has_validation_errors()

        self.assertTrue(errors(self.other_sample, self.member))
        self.assertTrue(errors(self.sample, self.viewer))
        self.assertFalse(RadiocarbonDating.objects.exists())
        self.assertFalse(errors(self.sample, self.member))
        self.assertEqual(RadiocarbonDating.objects.get().age, Decimal("2.5"))

    def test_dashboard_counts_the_measurement(self):
        self._dating(self.sample)
        self._dating(self.other_sample)
        tiles = {
            tile["title"]: tile["metric"]
            for tile in overview(self.member)["tiles"]
        }
        self.assertEqual(tiles["Measurements"], "1")

    def test_raw_measurement_project_filter_finds_it(self):
        raw = RawMeasurement.objects.create(
            project=self.project,
            device=Device.objects.create(name="SWL device"),
            researcher=Researcher.objects.create(
                academic_rank="D", position="WiMa"
            ),
            file="analysis/raw_data/raw.bin",
        )
        raw.sample.add(self.sample)
        # Django hides a filter that has only one choice.
        assign_perm("view_project", self.member, self.other_project)
        self.client.force_login(self.member)
        response = self.client.get(
            reverse("admin:analysis_rawmeasurement_changelist"),
            {"project__id__exact": self.project.pk},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["cl"].queryset), [raw])
        self.assertIn(
            "project",
            [
                getattr(spec, "field_path", None)
                for spec in response.context["cl"].filter_specs
            ],
        )
