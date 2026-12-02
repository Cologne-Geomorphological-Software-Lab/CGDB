"""Tests for ReferenceAdmin's object-level permission checks (tech debt LBG17).

has_delete_permission used to fall back to Django's default (a blanket
model-level check) while has_change_permission was already object-scoped -
a user granted only the blanket delete_reference permission could delete
any Reference row, not just ones they can change.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from django.contrib import admin as django_admin
from django.contrib.auth.models import User
from django.test import RequestFactory, TestCase
from django.urls import reverse
from guardian.shortcuts import assign_perm

from bibliography.admin import ReferenceAdmin, ReferenceAdminForm
from bibliography.models import Author, Reference
from prototype.tests.roles import give_role

if TYPE_CHECKING:
    from prototype.mixins import AuthenticatedHttpRequest


def _make_request(user: User) -> AuthenticatedHttpRequest:
    request = RequestFactory().get("/")
    request.user = user
    return cast("AuthenticatedHttpRequest", request)


class ReferenceAdminFormTest(TestCase):
    """Single-author references save; the lead author is not a second author (#243)."""

    @classmethod
    def setUpTestData(cls):
        cls.author = Author.objects.create(first_name="A", last_name="Uthor")

    def _form(self, **overrides) -> ReferenceAdminForm:
        data = {
            "title": "Single author, no abstract",
            "lead_author": self.author.pk,
            "type": "Paper",
            **overrides,
        }
        return ReferenceAdminForm(data=data)

    def test_single_author_without_abstract_is_valid(self):
        form = self._form()
        self.assertTrue(form.is_valid(), form.errors)

    def test_lead_author_cannot_be_second_author(self):
        form = self._form(second_author=[self.author.pk])
        self.assertFalse(form.is_valid())
        self.assertIn("second_author", form.errors)


class ReferenceAdminDeletePermissionTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.author = Author.objects.create(first_name="A", last_name="Uthor")
        cls.reference = Reference.objects.create(
            title="Löss und Paläoböden",
            year=2020,
            lead_author=cls.author,
            abstract="Ein Abstract.",
            type="Paper",
        )
        cls.scoped_user = User.objects.create_user(
            username="lbg17_scoped", password="pw"
        )
        cls.unscoped_user = User.objects.create_user(
            username="lbg17_unscoped", password="pw"
        )
        cls.superuser = User.objects.create_superuser(
            "lbg17_super", "s@test.com", "pw"
        )

    def setUp(self):
        self.admin_instance = ReferenceAdmin(Reference, django_admin.site)

    def test_delete_denied_without_object_permission(self):
        request = _make_request(self.unscoped_user)
        self.assertFalse(
            self.admin_instance.has_delete_permission(
                request, obj=self.reference
            )
        )

    def test_delete_granted_with_object_permission(self):
        assign_perm(
            "bibliography.delete_reference", self.scoped_user, self.reference
        )
        request = _make_request(self.scoped_user)
        self.assertTrue(
            self.admin_instance.has_delete_permission(
                request, obj=self.reference
            )
        )

    def test_delete_permission_on_one_reference_does_not_grant_another(self):
        """The exact gap this fix closes: a per-object grant must not act
        like a blanket model-level permission."""
        other_reference = Reference.objects.create(
            title="Andere Arbeit",
            year=2021,
            lead_author=self.author,
            abstract="x",
            type="Paper",
        )
        assign_perm(
            "bibliography.delete_reference", self.scoped_user, self.reference
        )
        request = _make_request(self.scoped_user)
        self.assertFalse(
            self.admin_instance.has_delete_permission(
                request, obj=other_reference
            )
        )

    def test_delete_no_obj_returns_true(self):
        """obj=None (changelist-level access check) is unaffected."""
        request = _make_request(self.unscoped_user)
        self.assertTrue(
            self.admin_instance.has_delete_permission(request, obj=None)
        )

    def test_delete_superuser_always_true(self):
        request = _make_request(self.superuser)
        self.assertTrue(
            self.admin_instance.has_delete_permission(
                request, obj=self.reference
            )
        )


class AuthorReferenceInlineTest(TestCase):
    """The author page lists references but does not edit existing ones.

    Changing a reference needs the permission on that record, which only the
    reference's own page checks (CreatorScopedEditMixin).
    """

    def setUp(self) -> None:
        self.author = Author.objects.create(last_name="Doe", first_name="Jo")
        self.reference = Reference.objects.create(
            title="Original", year=2020, type="Paper", lead_author=self.author
        )
        # The PI role may change and delete references in general, so only
        # the inline can stop the edits below.
        user = give_role(
            User.objects.create_user(username="author_editor", is_staff=True)
        )
        self.client.force_login(user)
        self.url = reverse(
            "admin:bibliography_author_change", args=[self.author.pk]
        )

    def _save(self, total: int, **rows: str) -> None:
        response = self.client.post(
            self.url,
            {
                "last_name": "Doe",
                "first_name": "Jo",
                "lead_author-TOTAL_FORMS": str(total),
                "lead_author-INITIAL_FORMS": "1",
                "lead_author-0-id": str(self.reference.pk),
                "lead_author-0-lead_author": str(self.author.pk),
                "lead_author-0-title": "Original",
                "lead_author-0-year": "2020",
                "lead_author-0-type": "Paper",
                **{f"lead_author-{key}": val for key, val in rows.items()},
            },
        )
        self.assertEqual(response.status_code, 302)

    def test_existing_reference_is_listed_with_a_link(self) -> None:
        response = self.client.get(self.url)
        self.assertContains(response, "Original")
        self.assertContains(
            response,
            reverse(
                "admin:bibliography_reference_change", args=[self.reference.pk]
            ),
        )

    def test_existing_reference_cannot_be_changed(self) -> None:
        self._save(1, **{"0-title": "Changed"})
        self.reference.refresh_from_db()
        self.assertEqual(self.reference.title, "Original")

    def test_existing_reference_cannot_be_deleted(self) -> None:
        self._save(1, **{"0-DELETE": "on"})
        self.assertTrue(
            Reference.objects.filter(pk=self.reference.pk).exists()
        )

    def test_reference_can_be_added(self) -> None:
        self._save(
            2,
            **{
                "1-lead_author": str(self.author.pk),
                "1-title": "New",
                "1-year": "2021",
                "1-type": "Paper",
            },
        )
        self.assertTrue(Reference.objects.filter(title="New").exists())
