"""Researchers with their own names and an optional login (#355).

Covers the ORCID constraint, the admin form and list, the duplicate-name
warning, the role permissions for Organisation, the cleanup command and the
data migration that copies names from users.
"""

from __future__ import annotations

from io import StringIO

from django.contrib.auth.models import User
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.urls import reverse

from prototype.admin import ResearcherAdminForm
from prototype.models import (
    UNNAMED_RESEARCHER,
    Organisation,
    Researcher,
)
from prototype.tests.roles import give_role


def _form_data(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "given_name": "",
        "family_name": "",
        "email": "",
        "orcid": "",
        "organisation": "",
        "academic_rank": "D",
        "position": "WiMa",
        "user": "",
    }
    data.update(overrides)
    return data


class OrcidConstraintTest(TestCase):
    def test_filled_orcid_is_unique(self):
        Researcher.objects.create(family_name="A", orcid="0000-0001-2345-6789")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Researcher.objects.create(
                family_name="B", orcid="0000-0001-2345-6789"
            )

    def test_empty_orcid_may_repeat(self):
        Researcher.objects.create(family_name="A", orcid="")
        Researcher.objects.create(family_name="B", orcid="")
        self.assertEqual(Researcher.objects.filter(orcid="").count(), 2)


class ResearcherFormTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            username="form_u", first_name="Anna", last_name="Schmidt"
        )

    def test_without_user_needs_family_name(self):
        form = ResearcherAdminForm(data=_form_data())
        self.assertFalse(form.is_valid())
        self.assertIn("family_name", form.errors)

    def test_without_user_saves_with_own_name(self):
        form = ResearcherAdminForm(
            data=_form_data(given_name="Ngozi", family_name="Okafor")
        )
        self.assertTrue(form.is_valid(), form.errors)
        researcher = form.save()
        self.assertIsNone(researcher.user)
        self.assertEqual(str(researcher), "Okafor, Ngozi")

    def test_empty_names_are_taken_from_the_user(self):
        form = ResearcherAdminForm(data=_form_data(user=self.user.pk))
        self.assertTrue(form.is_valid(), form.errors)
        researcher = form.save()
        self.assertEqual(researcher.family_name, "Schmidt")
        self.assertEqual(researcher.given_name, "Anna")

    def test_entered_names_win_over_the_user(self):
        form = ResearcherAdminForm(
            data=_form_data(
                user=self.user.pk, given_name="Anne", family_name="Schmitt"
            )
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(str(form.save()), "Schmitt, Anne")

    def test_user_without_last_name_still_needs_family_name(self):
        nameless = User.objects.create_user(username="nameless_u")
        form = ResearcherAdminForm(data=_form_data(user=nameless.pk))
        self.assertFalse(form.is_valid())
        self.assertIn("family_name", form.errors)


class ResearcherInDropdownTest(TestCase):
    """A researcher without a login appears by name where people are chosen."""

    def test_project_lead_autocomplete_finds_researcher_by_name(self):
        Researcher.objects.create(
            family_name="Okafor", given_name="Ngozi", position="EX"
        )
        self.client.force_login(
            User.objects.create_superuser(username="ac_admin", password="pw")
        )
        response = self.client.get(
            reverse("admin:autocomplete"),
            {
                "app_label": "prototype",
                "model_name": "project",
                "field_name": "principal_investigator",
                "term": "okafor",
            },
        )
        self.assertEqual(response.status_code, 200)
        texts = [item["text"] for item in response.json()["results"]]
        self.assertEqual(texts, ["Okafor, Ngozi"])


class ResearcherAdminTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin_user = User.objects.create_superuser(
            username="res_admin", password="pw"
        )

    def setUp(self):
        self.client.force_login(self.admin_user)

    def test_changelist_shows_researcher_without_user(self):
        Researcher.objects.create(family_name="Okafor", given_name="Ngozi")
        response = self.client.get(
            reverse("admin:prototype_researcher_changelist")
        )
        self.assertContains(response, "Okafor, Ngozi")

    def test_search_finds_own_names(self):
        Researcher.objects.create(family_name="Okafor", given_name="Ngozi")
        Researcher.objects.create(family_name="Schmidt", given_name="Anna")
        response = self.client.get(
            reverse("admin:prototype_researcher_changelist"), {"q": "okafor"}
        )
        self.assertContains(response, "Okafor, Ngozi")
        self.assertNotContains(response, "Schmidt, Anna")

    def test_same_name_warns_but_saves(self):
        Researcher.objects.create(family_name="Okafor", given_name="Ngozi")
        response = self.client.post(
            reverse("admin:prototype_researcher_add"),
            _form_data(family_name="okafor", given_name="Ngozi"),
            follow=True,
        )
        self.assertEqual(
            Researcher.objects.filter(family_name__iexact="okafor").count(), 2
        )
        warnings = [str(m) for m in response.context["messages"]]
        self.assertTrue(
            any("already have the name" in m for m in warnings), warnings
        )

    def test_new_name_gives_no_warning(self):
        response = self.client.post(
            reverse("admin:prototype_researcher_add"),
            _form_data(family_name="Okafor", given_name="Ngozi"),
            follow=True,
        )
        warnings = [str(m) for m in response.context["messages"]]
        self.assertFalse(any("already have the name" in m for m in warnings))


class OrganisationRolePermissionTest(TestCase):
    def test_researcher_role_may_add_organisations(self):
        user = give_role(
            User.objects.create_user(username="org_role_u"), "Researcher"
        )
        self.assertTrue(user.has_perm("prototype.add_organisation"))
        self.assertFalse(user.has_perm("prototype.delete_organisation"))

    def test_viewer_role_may_only_view_organisations(self):
        user = give_role(
            User.objects.create_user(username="org_viewer_u"), "Viewer"
        )
        self.assertTrue(user.has_perm("prototype.view_organisation"))
        self.assertFalse(user.has_perm("prototype.add_organisation"))


class OrganisationTest(TestCase):
    def test_organisation_deletion_is_blocked_while_in_use(self):
        org = Organisation.objects.create(name="Poznań Radiocarbon Laboratory")
        Researcher.objects.create(family_name="Nowak", organisation=org)
        with self.assertRaises(IntegrityError), transaction.atomic():
            org.delete()


class ListUnnamedResearchersCommandTest(TestCase):
    def test_lists_placeholder_names(self):
        unnamed = Researcher.objects.create(family_name=UNNAMED_RESEARCHER)
        Researcher.objects.create(family_name="Okafor")
        out = StringIO()
        call_command("list_unnamed_researchers", stdout=out)
        self.assertIn(f"Researcher {unnamed.pk}:", out.getvalue())
        self.assertIn("1 researcher(s) without a name", out.getvalue())

    def test_reports_when_all_have_names(self):
        Researcher.objects.create(family_name="Okafor")
        out = StringIO()
        call_command("list_unnamed_researchers", stdout=out)
        self.assertIn("Every researcher has a name.", out.getvalue())


_MIGRATE_FROM = [("prototype", "0006_create_cache_table")]
_MIGRATE_TO = [("prototype", "0007_researcher_names_and_organisation")]


class ResearcherNameMigrationTest(TransactionTestCase):
    """Runs migration 0007 on researchers created with the old schema."""

    def setUp(self):
        executor = MigrationExecutor(connection)
        executor.migrate(_MIGRATE_FROM)
        old_apps = executor.loader.project_state(_MIGRATE_FROM).apps
        OldUser = old_apps.get_model("auth", "User")
        OldResearcher = old_apps.get_model("prototype", "Researcher")

        named = OldUser.objects.create(
            username="mig_named", first_name=" Anna ", last_name="Schmidt"
        )
        no_last = OldUser.objects.create(username="mig_nolast", first_name="Ngozi")
        self.with_user = OldResearcher.objects.create(
            user=named, academic_rank="D", position="WiMa"
        ).pk
        self.user_without_last_name = OldResearcher.objects.create(
            user=no_last, academic_rank="S", position="SHK"
        ).pk
        self.without_user = OldResearcher.objects.create(
            academic_rank="U", position="EX"
        ).pk

        executor = MigrationExecutor(connection)
        executor.migrate(_MIGRATE_TO)
        self.new_apps = executor.loader.project_state(_MIGRATE_TO).apps

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())

    def _get(self, pk: int):
        return self.new_apps.get_model("prototype", "Researcher").objects.get(
            pk=pk
        )

    def test_names_are_copied_from_the_user(self):
        researcher = self._get(self.with_user)
        self.assertEqual(researcher.family_name, "Schmidt")
        self.assertEqual(researcher.given_name, "Anna")

    def test_user_without_last_name_gets_placeholder(self):
        researcher = self._get(self.user_without_last_name)
        self.assertEqual(researcher.family_name, UNNAMED_RESEARCHER)
        self.assertEqual(researcher.given_name, "Ngozi")

    def test_researcher_without_user_gets_placeholder(self):
        researcher = self._get(self.without_user)
        self.assertEqual(researcher.family_name, UNNAMED_RESEARCHER)
        self.assertEqual(researcher.given_name, "")


class OrcidDuplicateMigrationTest(TransactionTestCase):
    """Migration 0007 stops with a readable message on shared ORCIDs."""

    def tearDown(self):
        # The failed migration rolled back, so the duplicates still sit in the
        # old schema and would stop the forward migration again.
        old_apps = MigrationExecutor(connection).loader.project_state(
            _MIGRATE_FROM
        ).apps
        old_apps.get_model("prototype", "Researcher").objects.all().delete()
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_shared_orcid_stops_the_migration(self):
        executor = MigrationExecutor(connection)
        executor.migrate(_MIGRATE_FROM)
        old_apps = executor.loader.project_state(_MIGRATE_FROM).apps
        OldResearcher = old_apps.get_model("prototype", "Researcher")
        for _ in range(2):
            OldResearcher.objects.create(
                academic_rank="D", position="WiMa", orcid="0000-0002-0000-0001"
            )
        executor = MigrationExecutor(connection)
        with self.assertRaisesMessage(RuntimeError, "0000-0002-0000-0001"):
            executor.migrate(_MIGRATE_TO)
