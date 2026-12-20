"""Relations on the field data forms use autocomplete fields (#215).

The forms used to show raw primary keys ("1") for a location's project or
a transect's campaign. The autocomplete has to offer exactly what the form
accepts, never records of a project the user cannot see, and page through
a fixed order.
"""

from __future__ import annotations

import warnings
from typing import ClassVar

from django.contrib.auth.models import User
from django.core.paginator import UnorderedObjectListWarning
from django.test import TestCase
from django.urls import reverse
from guardian.shortcuts import assign_perm

from field_data.models import (
    Campaign,
    CoreSection,
    ExposureType,
    Location,
    StudyArea,
)
from prototype.models import Project
from prototype.tests.roles import give_role


def _autocomplete_ids(
    test: TestCase, model_name: str, field_name: str, page: int = 1
) -> tuple[list[str], bool]:
    """The ids the autocomplete of *model_name*.*field_name* offers on *page*."""
    with warnings.catch_warnings():
        warnings.simplefilter("error", UnorderedObjectListWarning)
        response = test.client.get(
            reverse("admin:autocomplete"),
            {
                "app_label": "field_data",
                "model_name": model_name,
                "field_name": field_name,
                "term": "",
                "page": str(page),
            },
        )
    test.assertEqual(response.status_code, 200)
    data = response.json()
    return [row["id"] for row in data["results"]], data["pagination"]["more"]


class AutocompleteWidgetTest(TestCase):
    """The forms render these relations as autocomplete fields."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin_user = User.objects.create_superuser(
            username="acf_admin", password="pw", email="acf@test.com"
        )

    def test_add_forms_use_autocomplete_fields(self) -> None:
        self.client.force_login(self.admin_user)
        forms = {
            "location": ["project", "reference", "campaign"],
            "campaign": ["project"],
            "coresection": ["location", "split_from"],
            "transect": ["study_area", "campaign"],
        }
        for model_name, fields in forms.items():
            response = self.client.get(reverse(f"admin:field_data_{model_name}_add"))
            self.assertEqual(response.status_code, 200)
            form = response.context["adminform"].form
            for field in fields:
                with self.subTest(model=model_name, field=field):
                    attrs = form.fields[field].widget.widget.attrs
                    widget_attrs = form.fields[field].widget.widget.build_attrs(
                        attrs
                    )
                    self.assertIn("admin-autocomplete", widget_attrs["class"])


class AutocompleteAccessTest(TestCase):
    """The autocomplete never offers records of a hidden project."""

    addable: ClassVar[Project]
    viewable: ClassVar[Project]
    hidden: ClassVar[Project]
    editor: ClassVar[User]

    @classmethod
    def setUpTestData(cls) -> None:
        cls.addable = Project.objects.create(
            title="Addable", label="ACF01", status="ACTIVE"
        )
        cls.viewable = Project.objects.create(
            title="Viewable", label="ACF02", status="ACTIVE"
        )
        cls.hidden = Project.objects.create(
            title="Hidden", label="ACF03", status="ACTIVE"
        )
        cls.editor = User.objects.create_user(
            username="acf_editor", password="pw", is_staff=True
        )
        give_role(cls.editor)
        for perm in ("view_project", "add_project", "change_project"):
            assign_perm(perm, cls.editor, cls.addable)
        assign_perm("view_project", cls.editor, cls.viewable)
        borehole = ExposureType.objects.create(
            main_type="B", abbreviation="BH", name_ger="Bohrung", name_en="Core"
        )
        cls.records = {}
        for project in (cls.addable, cls.viewable, cls.hidden):
            location = Location.objects.create(
                identifier=f"LOC-{project.label}",
                data_source="internal",
                project=project,
                exposure_type=borehole,
            )
            cls.records[project.label] = {
                "location": location,
                "campaign": Campaign.objects.create(
                    label=f"C-{project.label}", project=project
                ),
                "study_area": StudyArea.objects.create(
                    label=f"SA-{project.label}", project=project
                ),
                "core_section": CoreSection.objects.create(
                    location=location, identifier=1
                ),
            }

    def setUp(self) -> None:
        self.client.force_login(self.editor)

    def _ids(self, kind: str, *labels: str) -> set[str]:
        return {str(self.records[label][kind].pk) for label in labels}

    def test_project_offers_only_projects_the_user_may_add_to(self) -> None:
        for model_name in ("location", "campaign"):
            with self.subTest(model=model_name):
                ids, _ = _autocomplete_ids(self, model_name, "project")
                self.assertEqual(ids, [str(self.addable.pk)])

    def test_related_records_of_hidden_projects_are_never_offered(self) -> None:
        cases = [
            ("location", "campaign", "campaign"),
            ("coresection", "location", "location"),
            ("coresection", "split_from", "core_section"),
            ("transect", "study_area", "study_area"),
            ("transect", "campaign", "campaign"),
        ]
        for model_name, field_name, kind in cases:
            with self.subTest(model=model_name, field=field_name):
                ids, _ = _autocomplete_ids(self, model_name, field_name)
                self.assertEqual(set(ids) & self._ids(kind, "ACF03"), set())
                self.assertLessEqual(self._ids(kind, "ACF01"), set(ids))


class AutocompleteOrderTest(TestCase):
    """Campaigns and study areas page through a fixed order."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin_user = User.objects.create_superuser(
            username="acf_order", password="pw", email="acfo@test.com"
        )
        project = Project.objects.create(
            title="Order", label="ACFO", status="ACTIVE"
        )
        # Created in reverse, so that creation order and label order differ;
        # 25 entries fill more than one page of 20.
        labels = [f"L{n:02d}" for n in range(25)][::-1]
        cls.campaigns = [
            Campaign.objects.create(label=label, project=project)
            for label in labels
        ]
        cls.study_areas = [
            StudyArea.objects.create(label=label, project=project)
            for label in labels
        ]

    def _all_pages(self, model_name: str, field_name: str) -> list[str]:
        ids: list[str] = []
        page = 1
        while True:
            page_ids, more = _autocomplete_ids(self, model_name, field_name, page)
            ids += page_ids
            if not more:
                return ids
            page += 1

    def test_campaigns_by_label(self) -> None:
        self.client.force_login(self.admin_user)
        expected = sorted(self.campaigns, key=lambda c: c.label)
        self.assertEqual(
            self._all_pages("transect", "campaign"), [str(c.pk) for c in expected]
        )

    def test_study_areas_by_label(self) -> None:
        self.client.force_login(self.admin_user)
        expected = sorted(self.study_areas, key=lambda s: s.label)
        self.assertEqual(
            self._all_pages("transect", "study_area"),
            [str(s.pk) for s in expected],
        )
