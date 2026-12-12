"""Project form: optional research group, lead separate from access (#356).

Covers saving without research group or group head, the warning for project
leads without access, and the short researcher form behind the "+" next to
the project lead field.
"""

from __future__ import annotations

from django.contrib.admin.options import IS_POPUP_VAR
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from prototype.models import Project, Researcher, ResearchGroup

_WARNING = "is entered as project lead but is not a member"


def _project_data(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "title": "Löss Niederrhein",
        "label": "LOESS-NR",
        "subtitle": "",
        "status": "ACTIVE",
        "kind": "research",
        "description": "",
        "principal_investigator": [],
        "associated_investigator": [],
        "research_group": [],
        "members": [],
        # Permission inline (empty)
        "projectuserobjectpermission_set-TOTAL_FORMS": "0",
        "projectuserobjectpermission_set-INITIAL_FORMS": "0",
        "projectuserobjectpermission_set-MIN_NUM_FORMS": "0",
        "projectuserobjectpermission_set-MAX_NUM_FORMS": "1000",
    }
    data.update(overrides)
    return data


class _AdminTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin_user = User.objects.create_superuser(
            username="team_admin", password="pw"
        )

    def setUp(self):
        self.client.force_login(self.admin_user)

    def _warnings(self, response) -> list[str]:
        return [str(m) for m in response.context["messages"]]


class OptionalResearchGroupTest(_AdminTestCase):
    def test_project_saves_without_research_group(self):
        lead = Researcher.objects.create(family_name="Okafor", position="EX")
        response = self.client.post(
            reverse("admin:prototype_project_add"),
            _project_data(principal_investigator=[lead.pk]),
        )
        self.assertEqual(response.status_code, 302, response.content[:2000])
        project = Project.objects.get(label="LOESS-NR")
        self.assertFalse(project.research_group.exists())

    def test_project_still_needs_a_lead(self):
        response = self.client.post(
            reverse("admin:prototype_project_add"), _project_data()
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "principal_investigator",
            response.context["adminform"].form.errors,
        )

    def test_group_saves_without_head(self):
        response = self.client.post(
            reverse("admin:prototype_researchgroup_add"),
            {"label": "AG Geomorphologie", "head_of_group": ""},
        )
        self.assertEqual(response.status_code, 302)
        group = ResearchGroup.objects.get(label="AG Geomorphologie")
        self.assertIsNone(group.head_of_group)


class LeadWithoutAccessWarningTest(_AdminTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.lead_user = User.objects.create_user(username="lead_u")
        cls.lead_with_user = Researcher.objects.create(
            family_name="Schmidt", given_name="Anna", user=cls.lead_user
        )
        cls.lead_without_user = Researcher.objects.create(
            family_name="Okafor", given_name="Ngozi", position="EX"
        )

    def _save(self, **overrides: object):
        return self.client.post(
            reverse("admin:prototype_project_add"),
            _project_data(**overrides),
            follow=True,
        )

    def test_lead_with_user_who_is_no_member_is_warned_about(self):
        response = self._save(principal_investigator=[self.lead_with_user.pk])
        warnings = [w for w in self._warnings(response) if _WARNING in w]
        self.assertEqual(len(warnings), 1, warnings)
        self.assertIn("Schmidt, Anna", warnings[0])

    def test_lead_who_is_a_member_gives_no_warning(self):
        response = self._save(
            principal_investigator=[self.lead_with_user.pk],
            members=[self.lead_user.pk],
        )
        self.assertFalse(
            any(_WARNING in w for w in self._warnings(response))
        )

    def test_lead_without_user_gives_no_warning(self):
        response = self._save(
            principal_investigator=[self.lead_without_user.pk]
        )
        self.assertFalse(
            any(_WARNING in w for w in self._warnings(response))
        )

    def test_lead_does_not_become_a_member(self):
        self._save(principal_investigator=[self.lead_with_user.pk])
        project = Project.objects.get(label="LOESS-NR")
        self.assertFalse(project.members.filter(pk=self.lead_user.pk).exists())


class ResearcherPopupFormTest(_AdminTestCase):
    def _popup_url(self) -> str:
        return f"{reverse('admin:prototype_researcher_add')}?{IS_POPUP_VAR}=1"

    def test_popup_asks_only_for_name_position_and_organisation(self):
        response = self.client.get(self._popup_url())
        fields = set(response.context["adminform"].form.fields)
        self.assertEqual(
            fields, {"given_name", "family_name", "position", "organisation"}
        )

    def test_popup_saves_a_person_without_user(self):
        response = self.client.post(
            self._popup_url(),
            {
                "given_name": "Ngozi",
                "family_name": "Okafor",
                "position": "EX",
                "organisation": "",
                IS_POPUP_VAR: "1",
            },
        )
        self.assertEqual(response.status_code, 200)
        researcher = Researcher.objects.get(family_name="Okafor")
        self.assertIsNone(researcher.user)
        self.assertEqual(researcher.academic_rank, "U")

    def test_full_form_keeps_all_fields(self):
        response = self.client.get(reverse("admin:prototype_researcher_add"))
        fields = set(response.context["adminform"].form.fields)
        self.assertIn("user", fields)
        self.assertIn("academic_rank", fields)

    def test_project_lead_field_offers_the_plus(self):
        response = self.client.get(reverse("admin:prototype_project_add"))
        widget = response.context["adminform"].form.fields[
            "principal_investigator"
        ].widget
        self.assertTrue(widget.can_add_related)
