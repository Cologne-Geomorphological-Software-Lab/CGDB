"""Tests for drilling methods and core sections (#359).

Covers the drilling fields on Location, the CoreSection rules, splitting
into halves, the sample rules K2, K4 and K6 from #357, the listings of
existing problems, and access through admin and API.
"""

from __future__ import annotations

from decimal import Decimal
from io import StringIO
from typing import Any, ClassVar

from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from guardian.shortcuts import assign_perm
from rest_framework.test import APIClient

from field_data.consistency import (
    find_violations,
    move_sample_with_subsamples,
    split_core_section,
)
from field_data.models import (
    CoreSection,
    DrillingMethod,
    ExposureType,
    Location,
    Sample,
)
from prototype.models import Project
from prototype.tests.roles import give_role


class _Setup(TestCase):
    """Two boreholes and an outcrop in one project."""

    project: ClassVar[Project]
    borehole_type: ClassVar[ExposureType]
    outcrop_type: ClassVar[ExposureType]
    corer: ClassVar[DrillingMethod]
    auger: ClassVar[DrillingMethod]
    bh1: ClassVar[Location]
    bh2: ClassVar[Location]
    outcrop: ClassVar[Location]

    @classmethod
    def setUpTestData(cls) -> None:
        cls.project = Project.objects.create(
            title="Cores", label="COR01", status="ACTIVE"
        )
        cls.borehole_type = ExposureType.objects.create(
            main_type="B", abbreviation="BH", name_ger="Bohrung", name_en="Core"
        )
        cls.outcrop_type = ExposureType.objects.create(
            main_type="O",
            abbreviation="OC",
            name_ger="Aufschluss",
            name_en="Outcrop",
        )
        cls.corer = DrillingMethod.objects.create(
            abbreviation="PC",
            name_ger="Rammkernsonde",
            name_en="Percussion corer",
            liner_possible=True,
        )
        cls.auger = DrillingMethod.objects.create(
            abbreviation="GA",
            name_ger="Pürckhauer",
            name_en="Gouge auger",
        )
        cls.bh1 = cls.location("BH1", cls.borehole_type)
        cls.bh2 = cls.location("BH2", cls.borehole_type)
        cls.outcrop = cls.location("OC1", cls.outcrop_type)

    @classmethod
    def location(cls, identifier: str, exposure: ExposureType) -> Location:
        return Location.objects.create(
            identifier=identifier,
            data_source="internal",
            project=cls.project,
            exposure_type=exposure,
        )

    def section(
        self,
        identifier: str = "1",
        location: Location | None = None,
        top: str = "100",
        bottom: str = "200",
    ) -> CoreSection:
        return CoreSection.objects.create(
            location=location or self.bh1,
            identifier=identifier,
            depth_top=Decimal(top),
            depth_bottom=Decimal(bottom),
        )


class DrillingMethodTest(_Setup):
    """Drilling method and liner belong to boreholes only."""

    def test_borehole_takes_method_and_liner(self) -> None:
        self.bh1.drilling_method = self.corer
        self.bh1.liner = True
        self.bh1.save()

    def test_outcrop_rejects_a_drilling_method(self) -> None:
        self.outcrop.drilling_method = self.corer
        with self.assertRaises(ValidationError) as ctx:
            self.outcrop.save()
        self.assertIn("drilling_method", ctx.exception.message_dict)

    def test_outcrop_rejects_a_liner(self) -> None:
        self.outcrop.liner = True
        with self.assertRaises(ValidationError) as ctx:
            self.outcrop.save()
        self.assertIn("liner", ctx.exception.message_dict)

    def test_liner_needs_a_method_that_allows_one(self) -> None:
        self.bh1.drilling_method = self.auger
        self.bh1.liner = True
        with self.assertRaises(ValidationError) as ctx:
            self.bh1.save()
        self.assertIn("liner", ctx.exception.message_dict)

    def test_method_in_use_cannot_be_deleted(self) -> None:
        from django.db.models import RestrictedError

        self.bh1.drilling_method = self.auger
        self.bh1.save()
        with self.assertRaises(RestrictedError):
            self.auger.delete()

    def test_command_lists_liners_outside_boreholes(self) -> None:
        Location.objects.filter(pk=self.outcrop.pk).update(liner=True)
        out = StringIO()
        call_command("list_misplaced_liners", stdout=out)
        self.assertIn("Location 'OC1'", out.getvalue())
        self.assertIn("1 location(s)", out.getvalue())

    def test_only_superusers_edit_drilling_methods(self) -> None:
        pi = give_role(User.objects.create_user(username="dm_pi"))
        self.assertTrue(pi.has_perm("field_data.view_drillingmethod"))
        self.assertFalse(pi.has_perm("field_data.add_drillingmethod"))
        self.assertFalse(pi.has_perm("field_data.change_drillingmethod"))


class CoreSectionTest(_Setup):
    """Core sections belong to boreholes and halves match their whole."""

    def test_section_needs_a_borehole(self) -> None:
        with self.assertRaises(ValidationError) as ctx:
            self.section(location=self.outcrop)
        self.assertIn("location", ctx.exception.message_dict)

    def test_bottom_must_be_below_top(self) -> None:
        with self.assertRaises(ValidationError) as ctx:
            self.section(top="200", bottom="100")
        self.assertIn("depth_bottom", ctx.exception.message_dict)

    def test_half_needs_its_whole_section(self) -> None:
        with self.assertRaises(ValidationError):
            CoreSection.objects.create(
                location=self.bh1, identifier="1", half=CoreSection.ARCHIVE
            )

    def test_half_must_match_its_whole_section(self) -> None:
        whole = self.section()
        with self.assertRaises(ValidationError) as ctx:
            CoreSection.objects.create(
                location=self.bh1,
                identifier="1",
                depth_top=Decimal(100),
                depth_bottom=Decimal(150),
                half=CoreSection.ARCHIVE,
                split_from=whole,
            )
        self.assertIn("depth_bottom", " ".join(ctx.exception.messages))

    def test_split_creates_matching_halves(self) -> None:
        whole = self.section()
        halves = split_core_section(whole)
        self.assertEqual(
            sorted(h.half for h in halves),
            [CoreSection.ARCHIVE, CoreSection.WORKING],
        )
        for half in halves:
            self.assertEqual(half.split_from, whole)
            self.assertEqual(half.depth_bottom, whole.depth_bottom)
        self.assertEqual(str(halves[0]), "BH1-1 (archive half)")

    def test_section_with_samples_cannot_change_location(self) -> None:
        section = self.section()
        Sample.objects.create(identifier="S", core_section=section)
        section.location = self.bh2
        with self.assertRaises(ValidationError) as ctx:
            section.save()
        self.assertIn("location", ctx.exception.message_dict)


class SampleCoreSectionTest(_Setup):
    """K2, K4 and K6 for samples taken from kept core material."""

    def test_location_is_taken_from_the_section(self) -> None:
        sample = Sample.objects.create(
            identifier="S", core_section=self.section()
        )
        self.assertEqual(sample.location, self.bh1)
        self.assertEqual(sample.project, self.project)

    def test_section_of_another_borehole_is_rejected(self) -> None:
        with self.assertRaises(ValidationError) as ctx:
            Sample.objects.create(
                identifier="S",
                location=self.bh2,
                core_section=self.section(),
            )
        self.assertIn("core_section", ctx.exception.message_dict)

    def test_sample_outside_the_section_depths_is_rejected(self) -> None:
        with self.assertRaises(ValidationError) as ctx:
            Sample.objects.create(
                identifier="S",
                core_section=self.section(),
                depth_top=Decimal(150),
                depth_bottom=Decimal(210),
            )
        self.assertIn("core_section", ctx.exception.message_dict)

    def test_sample_inside_the_section_depths_is_accepted(self) -> None:
        Sample.objects.create(
            identifier="S",
            core_section=self.section(),
            depth_top=Decimal(120),
            depth_bottom=Decimal(130),
        )

    def test_subsample_may_come_from_a_half(self) -> None:
        whole = self.section()
        archive, _working = split_core_section(whole)
        parent = Sample.objects.create(identifier="P", core_section=whole)
        child = Sample.objects.create(
            identifier="C", parent=parent, core_section=archive
        )
        self.assertEqual(child.core_section, archive)

    def test_subsample_from_another_section_is_rejected(self) -> None:
        parent = Sample.objects.create(
            identifier="P", core_section=self.section("1")
        )
        other = self.section("2", top="200", bottom="300")
        with self.assertRaises(ValidationError) as ctx:
            Sample.objects.create(
                identifier="C", parent=parent, core_section=other
            )
        self.assertIn("core_section", ctx.exception.message_dict)

    def test_subsample_takes_the_parents_section(self) -> None:
        section = self.section()
        parent = Sample.objects.create(identifier="P", core_section=section)
        child = Sample.objects.create(identifier="C", parent=parent)
        self.assertEqual(child.core_section, section)

    def test_section_change_with_subsamples_is_refused(self) -> None:
        parent = Sample.objects.create(
            identifier="P", core_section=self.section("1")
        )
        Sample.objects.create(identifier="C", parent=parent)
        parent.core_section = self.section("2", top="200", bottom="300")
        with self.assertRaises(ValidationError) as ctx:
            parent.save()
        self.assertIn("core_section", ctx.exception.message_dict)

    def test_move_takes_the_new_section(self) -> None:
        parent = Sample.objects.create(
            identifier="P", core_section=self.section()
        )
        child = Sample.objects.create(identifier="C", parent=parent)
        target = self.section("9", location=self.bh2)
        move_sample_with_subsamples(parent, self.bh2, None, target)
        child.refresh_from_db()
        self.assertEqual(child.location, self.bh2)
        self.assertEqual(child.core_section, target)

    def test_violations_are_listed(self) -> None:
        section = self.section()
        k2 = Sample.objects.create(identifier="K2", location=self.bh2)
        Sample.objects.filter(pk=k2.pk).update(core_section=section)
        k6 = Sample.objects.create(identifier="K6", core_section=section)
        Sample.objects.filter(pk=k6.pk).update(depth_bottom=Decimal(250))
        found = {(v.rule, v.identifier) for v in find_violations()}
        self.assertEqual(found, {("K2", "K2"), ("K6", "K6")})


class CoreSectionAccessTest(_Setup):
    """Core sections follow the borehole's project."""

    member: ClassVar[User]
    outsider: ClassVar[User]

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.member = give_role(
            User.objects.create_user(username="cs_member", is_staff=True),
            "Researcher",
        )
        for perm in ("view_project", "add_project", "change_project"):
            assign_perm(perm, cls.member, cls.project)
        cls.outsider = give_role(
            User.objects.create_user(username="cs_outsider", is_staff=True),
            "Researcher",
        )

    def api(self, user: User) -> Any:  # noqa: ANN401 — APIClient's stubs type responses as WSGIRequest
        client = APIClient()
        client.force_authenticate(user)
        return client

    def test_api_lists_sections_for_members_only(self) -> None:
        section = self.section()
        member_ids = [
            row["id"]
            for row in self.api(self.member)
            .get("/api/v1/core-sections/")
            .json()["results"]
        ]
        outsider_ids = [
            row["id"]
            for row in self.api(self.outsider)
            .get("/api/v1/core-sections/")
            .json()["results"]
        ]
        self.assertEqual(member_ids, [section.pk])
        self.assertEqual(outsider_ids, [])

    def test_api_lists_drilling_methods(self) -> None:
        response = self.api(self.outsider).get("/api/v1/drilling-methods/")
        self.assertEqual(response.status_code, 200)
        names = [row["name_en"] for row in response.json()["results"]]
        self.assertEqual(names, ["Gouge auger", "Percussion corer"])

    def test_admin_inline_appears_on_boreholes_only(self) -> None:
        self.section()
        self.client.force_login(self.member)
        borehole = self.client.get(
            reverse("admin:field_data_location_change", args=[self.bh1.pk])
        )
        outcrop = self.client.get(
            reverse(
                "admin:field_data_location_change", args=[self.outcrop.pk]
            )
        )
        self.assertContains(borehole, "core_sections-TOTAL_FORMS")
        self.assertNotContains(outcrop, "core_sections-TOTAL_FORMS")

    def test_location_list_filters_on_kept_core(self) -> None:
        self.section()
        self.client.force_login(self.member)
        response = self.client.get(
            reverse("admin:field_data_location_changelist"),
            {"has_core_sections": "yes"},
        )
        shown = list(response.context["cl"].result_list)
        self.assertEqual(shown, [self.bh1])

    def test_split_action_skips_sections_already_split(self) -> None:
        whole = self.section()
        split_core_section(whole)
        fresh = self.section("2", top="200", bottom="300")
        self.client.force_login(self.member)
        self.client.post(
            reverse("admin:field_data_coresection_changelist"),
            {
                "action": "split_into_halves",
                ACTION_CHECKBOX_NAME: [whole.pk, fresh.pk],
            },
        )
        self.assertEqual(whole.halves.count(), 2)  # pyright: ignore[reportAttributeAccessIssue]  # reverse FK related_name accessor
        self.assertEqual(fresh.halves.count(), 2)  # pyright: ignore[reportAttributeAccessIssue]  # see above

    def test_sample_form_offers_only_the_boreholes_sections(self) -> None:
        own = self.section()
        self.section("7", location=self.bh2)
        sample = Sample.objects.create(identifier="S", location=self.bh1)
        self.client.force_login(self.member)
        response = self.client.get(
            reverse("admin:autocomplete"),
            {
                "app_label": "field_data",
                "model_name": "sample",
                "field_name": "core_section",
                "term": "",
            },
            HTTP_REFERER="http://testserver"
            + reverse("admin:field_data_sample_change", args=[sample.pk]),
        )
        ids = [item["id"] for item in response.json()["results"]]
        self.assertEqual(ids, [str(own.pk)])
