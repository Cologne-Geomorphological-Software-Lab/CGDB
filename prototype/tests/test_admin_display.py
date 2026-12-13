"""Tests for names, titles and formats shown in the admin (#212, #252, #274).

Covers the product name in page titles, readable app and model names,
ISO dates, the dashboard tiles' footer, the map page title, and add forms
without ID and audit fields.
"""

from __future__ import annotations

import datetime

from django.apps import apps
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import formats

from field_data.models import Country, Location
from prototype.models import Project
from prototype.views import _footer


class _AdminSetup(TestCase):
    """A logged-in superuser."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin = User.objects.create_superuser(
            username="display_admin", password="pw"
        )

    def setUp(self) -> None:
        self.client.force_login(self.admin)


class TitleTest(_AdminSetup):
    """Every tab ends in the product name, not in Django's default."""

    def test_changelist_title(self) -> None:
        response = self.client.get(
            reverse("admin:field_data_sample_changelist")
        )
        self.assertContains(response, "| CGDB</title>", html=False)
        self.assertNotContains(response, "Django site admin")

    def test_dashboard_title_and_heading(self) -> None:
        response = self.client.get(reverse("admin:index"))
        self.assertNotContains(response, "CGDB Administration")
        self.assertNotContains(response, "CGDB Dashboard")

    def test_login_page_names_cgdb(self) -> None:
        self.client.logout()
        response = self.client.get(reverse("admin:login"))
        self.assertContains(response, "CGDB")
        self.assertNotContains(response, "Django site admin")

    def test_map_page_has_a_title(self) -> None:
        response = self.client.get(reverse("map_dashboard"))
        self.assertEqual(response.context["title"], "Map")


class NamesTest(TestCase):
    """App and model names read as words."""

    def test_app_names(self) -> None:
        self.assertEqual(
            apps.get_app_config("field_data").verbose_name, "Field data"
        )
        self.assertEqual(
            apps.get_app_config("bibliography").verbose_name, "Literature"
        )
        self.assertEqual(
            apps.get_app_config("orchestration").verbose_name, "Maintenance"
        )

    def test_plurals_and_abbreviations(self) -> None:
        self.assertEqual(Country._meta.verbose_name_plural, "countries")
        # get_field() may also return a relation, which has no verbose_name
        # in the stubs; srid is a plain field.
        srid = Location._meta.get_field("srid")
        self.assertEqual(getattr(srid, "verbose_name", None), "SRID")


class FormatTest(TestCase):
    """Dates and times are shown as ISO 8601."""

    def test_date_and_datetime(self) -> None:
        self.assertEqual(
            formats.date_format(datetime.date(2026, 11, 4)), "2026-11-04"
        )
        moment = datetime.datetime(2026, 11, 4, 10, 51)  # noqa: DTZ001  # formatting only
        self.assertEqual(
            formats.date_format(moment, "DATETIME_FORMAT"), "2026-11-04 10:51"
        )


class FooterTest(TestCase):
    """The dashboard tiles count new records."""

    def test_footer_counts(self) -> None:
        self.assertIn("+24 new", _footer(24, 30))
        self.assertIn("last 30 days", _footer(24, 30))

    def test_footer_without_new_records(self) -> None:
        self.assertIn("No new entries", _footer(0, 30))


class AddFormTest(_AdminSetup):
    """Add forms leave out ID and audit fields; change forms keep them."""

    def test_add_form_has_no_audit_fields(self) -> None:
        response = self.client.get(reverse("admin:prototype_project_add"))
        self.assertEqual(response.status_code, 200)
        fields = [
            name
            for fieldset in response.context["adminform"]
            for line in fieldset
            for name in line.fields
        ]
        self.assertNotIn("created_by", fields)
        self.assertNotIn("id", fields)
        self.assertIn("title", fields)

    def test_change_form_keeps_them(self) -> None:
        project = Project.objects.create(
            title="Shown", label="SHW", status="ACTIVE"
        )
        response = self.client.get(
            reverse("admin:prototype_project_change", args=[project.pk])
        )
        fields = [
            name
            for fieldset in response.context["adminform"]
            for line in fieldset
            for name in line.fields
        ]
        self.assertIn("created_by", fields)
