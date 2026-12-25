"""Tests for campaigns shared by several projects (#368).

A campaign is open to its lead project and to its participating
projects: locations and transects of other projects cannot use it.
"""

from __future__ import annotations

from typing import ClassVar

from django.core.exceptions import ValidationError
from django.test import TestCase

from field_data.models import Campaign, Location, StudyArea, Transect
from prototype.models import Project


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
