"""CGDB's copies of Unfold templates (#213, #274, #406).

The overrides in templates/ are copies of Unfold's files from one minor
version. These tests fail when Unfold moves to another minor version or
a new override appears, so the copies are compared before they drift;
docs/source/development/unfold.md describes the steps.
"""

from __future__ import annotations

from importlib.metadata import version
from pathlib import Path

import unfold
from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from analysis.admin import MicroXRFElementInline
from field_data.models import Sample
from prototype.models import Project

UNFOLD_CHECKED = "0.112"

OVERRIDES = {
    "admin/change_list_results.html",
    "admin/index.html",
    "unfold/helpers/add_link.html",
    "unfold/helpers/header_title.html",
    "unfold/helpers/tab_items.html",
}

_OWN = Path(settings.BASE_DIR) / "templates"
_UNFOLD = Path(unfold.__file__).parent / "templates"


class UnfoldOverridesTest(TestCase):
    """The overrides were checked against the installed Unfold."""

    def test_installed_minor_version_was_checked(self) -> None:
        installed = ".".join(version("django-unfold").split(".")[:2])
        self.assertEqual(
            installed,
            UNFOLD_CHECKED,
            "Unfold changed its minor version: compare the overrides in"
            " docs/source/development/unfold.md, then set UNFOLD_CHECKED.",
        )

    def test_every_override_is_listed(self) -> None:
        shadowing = {
            path.relative_to(_OWN).as_posix()
            for path in _OWN.rglob("*.html")
            if (_UNFOLD / path.relative_to(_OWN)).exists()
        }
        self.assertEqual(shadowing, OVERRIDES)

    def test_inline_options_are_unfold_options(self) -> None:
        """hide_title became show_title in Unfold 0.104."""
        self.assertFalse(MicroXRFElementInline.show_title)
        self.assertFalse(hasattr(MicroXRFElementInline, "hide_title"))


class AddButtonTest(TestCase):
    """The add button says what it adds (#274)."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin_user = User.objects.create_superuser(
            "add_button", password="pw"
        )

    def setUp(self) -> None:
        self.client.force_login(self.admin_user)

    def _assert_labelled(self, url: str) -> None:
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertRegex(
            response.content.decode(),
            r'class="addlink[^"]*">\s*<span[^>]*>add</span>\s*Add sample\s*</a>',
        )

    def test_list_page_shows_labelled_add_button(self) -> None:
        self._assert_labelled(reverse("admin:field_data_sample_changelist"))

    def test_change_form_shows_labelled_add_button(self) -> None:
        project = Project.objects.create(
            title="Add button", label="ADB01", status="ACTIVE"
        )
        sample = Sample.objects.create(identifier="ADD_BTN_1", project=project)
        self._assert_labelled(
            reverse("admin:field_data_sample_change", args=[sample.pk])
        )

    def test_add_form_has_no_add_button(self) -> None:
        response = self.client.get(reverse("admin:field_data_sample_add"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'class="addlink')


class TabItemsTest(TestCase):
    """The page's own tab gives up its mark to an open inline tab (#406)."""

    def test_sample_tab_is_marked_only_on_the_general_tab(self) -> None:
        admin_user = User.objects.create_superuser("tab_items", password="pw")
        project = Project.objects.create(
            title="Tab items", label="TAB01", status="ACTIVE"
        )
        sample = Sample.objects.create(identifier="TAB_1", project=project)
        change_url = reverse("admin:field_data_sample_change", args=[sample.pk])
        self.client.force_login(admin_user)
        response = self.client.get(change_url)
        self.assertRegex(
            response.content.decode(),
            rf'href="{change_url}" class="active"'
            r"\s+x-bind:class=\"\{'active': activeTab == 'general'\}\"",
        )
