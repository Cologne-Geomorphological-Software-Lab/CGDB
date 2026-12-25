"""Tests for campaigns shared by several projects (#368).

A campaign is open to its lead project and to its participating
projects: locations and transects of other projects cannot use it.
"""

from __future__ import annotations

from typing import Any, ClassVar

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from guardian.shortcuts import assign_perm
from rest_framework.test import APIClient

from field_data.models import Campaign, Location, StudyArea, Transect
from prototype.models import Project
from prototype.tests.roles import give_role


class _Setup(TestCase):
    """A lead project, a participating one and an unrelated one."""

    lead: ClassVar[Project]
    partner: ClassVar[Project]
    outsider: ClassVar[Project]
    campaign: ClassVar[Campaign]

    @classmethod
    def setUpTestData(cls) -> None:
        cls.lead, cls.partner, cls.outsider = (
            Project.objects.create(title=label, label=label, status="ACTIVE")
            for label in ("LEAD01", "PART01", "OUT01")
        )
        cls.campaign = Campaign.objects.create(label="TRIP", project=cls.lead)
        cls.campaign.participating_projects.add(cls.partner)

    def location(self, project: Project | None, **kwargs: object) -> Location:
        return Location(
            identifier="P1",
            data_source="internal",
            project=project,
            campaign=self.campaign,
            **kwargs,
        )

    def transect(self, project: Project) -> Transect:
        area = StudyArea.objects.create(label=f"Area {project}", project=project)
        return Transect(
            identifier="T1",
            study_area=area,
            campaign=self.campaign,
            description="Shared campaign",
        )


class LocationCampaignTest(_Setup):
    """A location uses only a campaign that is open to its project."""

    def test_lead_project(self) -> None:
        self.location(self.lead).full_clean()

    def test_participating_project(self) -> None:
        self.location(self.partner).full_clean()

    def test_other_project_is_rejected(self) -> None:
        with self.assertRaises(ValidationError) as ctx:
            self.location(self.outsider).full_clean()
        self.assertIn("campaign", ctx.exception.message_dict)

    def test_save_rejects_it_too(self) -> None:
        """save() runs full_clean(), so the import is covered."""
        with self.assertRaises(ValidationError):
            self.location(self.outsider).save()
        self.assertFalse(Location.objects.filter(project=self.outsider).exists())


class TransectCampaignTest(_Setup):
    """A transect uses only a campaign open to its study area's project."""

    def test_participating_project(self) -> None:
        self.transect(self.partner).full_clean()

    def test_other_project_is_rejected(self) -> None:
        with self.assertRaises(ValidationError) as ctx:
            self.transect(self.outsider).full_clean()
        self.assertIn("campaign", ctx.exception.message_dict)


class VisibilityTest(_Setup):
    """Members of a participating project see the campaign, read-only."""

    partner_member: ClassVar[User]
    outsider_member: ClassVar[User]

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.partner_member, cls.outsider_member = (
            give_role(
                User.objects.create_user(username=name, is_staff=True),
                "Researcher",
            )
            for name in ("partner_member", "outsider_member")
        )
        for perm in ("view_project", "add_project", "change_project"):
            assign_perm(perm, cls.partner_member, cls.partner)
            assign_perm(perm, cls.outsider_member, cls.outsider)

    def _change_page(self, user: User) -> int:
        self.client.force_login(user)
        return self.client.get(
            reverse("admin:field_data_campaign_change", args=[self.campaign.pk])
        ).status_code

    def test_partner_lists_the_campaign(self) -> None:
        self.client.force_login(self.partner_member)
        response = self.client.get(reverse("admin:field_data_campaign_changelist"))
        self.assertEqual(list(response.context["cl"].result_list), [self.campaign])

    def test_outsider_does_not(self) -> None:
        self.client.force_login(self.outsider_member)
        response = self.client.get(reverse("admin:field_data_campaign_changelist"))
        self.assertEqual(list(response.context["cl"].result_list), [])
        self.assertNotEqual(self._change_page(self.outsider_member), 200)

    def test_partner_views_but_does_not_change(self) -> None:
        self.assertEqual(self._change_page(self.partner_member), 200)
        response = self.client.post(
            reverse("admin:field_data_campaign_change", args=[self.campaign.pk]),
            {"label": "RENAMED", "project": self.partner.pk},
        )
        self.assertEqual(response.status_code, 403)
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.label, "TRIP")

    def test_partner_does_not_delete(self) -> None:
        self.client.force_login(self.partner_member)
        response = self.client.post(
            reverse("admin:field_data_campaign_delete", args=[self.campaign.pk]),
            {"post": "yes"},
        )
        self.assertEqual(response.status_code, 403)
        self.assertTrue(Campaign.objects.filter(pk=self.campaign.pk).exists())

    def test_partner_selects_it_for_a_location(self) -> None:
        self.client.force_login(self.partner_member)
        response = self.client.get(reverse("admin:field_data_location_add"))
        choices = response.context["adminform"].form.fields["campaign"].queryset
        self.assertIn(self.campaign, choices)

    def api(self, user: User) -> Any:  # noqa: ANN401 — APIClient's stubs type responses as WSGIRequest
        client = APIClient()
        client.force_authenticate(user)
        return client

    def test_api_lists_and_shows_it_to_the_partner(self) -> None:
        client = self.api(self.partner_member)
        rows = client.get("/api/v1/campaigns/").json()["results"]
        self.assertEqual([row["label"] for row in rows], ["TRIP"])
        detail = client.get(f"/api/v1/campaigns/{self.campaign.pk}/")
        self.assertEqual(detail.status_code, 200)

    def test_api_hides_it_from_the_outsider(self) -> None:
        detail = self.api(self.outsider_member).get(
            f"/api/v1/campaigns/{self.campaign.pk}/"
        )
        self.assertEqual(detail.status_code, 404)
