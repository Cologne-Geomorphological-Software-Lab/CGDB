"""Lists: status chips of samples and the text of an empty list (#478)."""

from __future__ import annotations

import re

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from field_data.models import Sample
from prototype.models import Project

_LIST = reverse("admin:field_data_sample_changelist")

# Unfold's classes for the label types default, primary and warning.
_GREY = "bg-base-500/8"
_PRIMARY = "bg-primary-100"
_ORANGE = "bg-orange-100"


class _AdminTest(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin_user = User.objects.create_superuser("lists", password="pw")

    def setUp(self) -> None:
        self.client.force_login(self.admin_user)


class StatusChipTest(_AdminTest):
    """Colour marks the states a reader acts on, not archived samples."""

    def _chip(self, status: str) -> str:
        project = Project.objects.create(title="Chips", label="CHP01", status="ACTIVE")
        Sample.objects.create(identifier="CHIP_1", project=project, status=status)
        html = self.client.get(_LIST).content.decode()
        match = re.search(r'class="field-colored_status.*?</td>', html, re.DOTALL)
        assert match is not None
        return match.group()

    def test_archived_is_grey(self) -> None:
        chip = self._chip("archived")
        self.assertIn(_GREY, chip)
        self.assertNotIn(_ORANGE, chip)

    def test_reviewed_uses_the_primary_palette(self) -> None:
        self.assertIn(_PRIMARY, self._chip("reviewed"))


class EmptyListTest(_AdminTest):
    """The empty list says whether a filter or a search hides records."""

    def test_list_without_records(self) -> None:
        response = self.client.get(_LIST)
        self.assertContains(response, "There are no samples yet.")
        self.assertNotContains(response, "yielded")
        self.assertNotContains(response, "Reset filters")

    def test_search_without_hits(self) -> None:
        response = self.client.get(_LIST, {"q": "nothing"})
        self.assertContains(response, "No samples match the filters or the search.")
        self.assertContains(response, "Reset filters")

    def test_filter_without_hits(self) -> None:
        response = self.client.get(_LIST, {"status__exact": "accepted"})
        self.assertContains(response, "No samples match the filters or the search.")
        self.assertContains(response, "Reset filters")
