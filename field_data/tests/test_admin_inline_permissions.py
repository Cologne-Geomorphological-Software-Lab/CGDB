"""Inlines apply the project rules of the records they edit.

An inline has no project check of its own: Django asks it only for the
model permission of the role. These tests cover the project half of
"role AND project" for adding and deleting rows on a parent's page.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.contrib import admin
from django.contrib.auth.models import User
from django.test import RequestFactory, TestCase
from django.urls import reverse
from guardian.shortcuts import assign_perm

from field_data.models import Layer, Location, Sample
from logistics.custody_admin import CustodyHistoryInline
from prototype.mixins import (
    HybridProjectPermissionMixin,
    NestedProjectPermissionMixin,
    ProjectBasedPermissionMixin,
    ProjectInlinePermissionMixin,
)
from prototype.models import Project
from prototype.tests.roles import give_role

if TYPE_CHECKING:
    from django.test.client import _MonkeyPatchedWSGIResponse as TestResponse

_PROJECT_MIXINS = (
    HybridProjectPermissionMixin,
    NestedProjectPermissionMixin,
    ProjectBasedPermissionMixin,
)


class InlineProjectPermissionTest(TestCase):
    """A Principal Investigator edits the samples on a location's page."""

    def setUp(self) -> None:
        self.project = Project.objects.create(title="P", label="P")
        self.location = Location.objects.create(
            identifier="L-1", project=self.project, easting=7, northing=51
        )
        self.sample = Sample.objects.create(
            identifier="S-1", project=self.project, location=self.location
        )
        self.user = give_role(
            User.objects.create_user(username="inline_pi", is_staff=True)
        )
        self._grant("view", "change")
        self.client.force_login(self.user)

    def _grant(self, *actions: str) -> None:
        for action in actions:
            assign_perm(f"{action}_project", self.user, self.project)

    def _save_samples(self, total: int, **rows: str) -> TestResponse:
        """Post the location form with the sample rows given in *rows*."""
        data = {
            "identifier": "L-1",
            "data_source": "internal",
            "location_type": "sampling_location",
            "project": self.project.pk,
            "easting": "7",
            "northing": "51",
            "srid": "4326",
            "layer_set-TOTAL_FORMS": "0",
            "layer_set-INITIAL_FORMS": "0",
            "field_data-fieldphoto-content_type-object_id-TOTAL_FORMS": "0",
            "field_data-fieldphoto-content_type-object_id-INITIAL_FORMS": "0",
            "sample_set-TOTAL_FORMS": str(total),
            "sample_set-INITIAL_FORMS": "1",
            "sample_set-0-id": str(self.sample.pk),
            "sample_set-0-location": str(self.location.pk),
            "sample_set-0-identifier": "S-1",
            **{f"sample_set-{key}": value for key, value in rows.items()},
        }
        return self.client.post(
            reverse(
                "admin:field_data_location_change", args=[self.location.pk]
            ),
            data,
        )

    def test_delete_needs_the_project_permission(self) -> None:
        response = self._save_samples(1, **{"0-DELETE": "on"})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Sample.objects.filter(pk=self.sample.pk).exists())

    def test_delete_with_the_project_permission(self) -> None:
        self._grant("delete")
        response = self._save_samples(1, **{"0-DELETE": "on"})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Sample.objects.filter(pk=self.sample.pk).exists())

    def test_add_needs_the_project_permission(self) -> None:
        self._save_samples(2, **{"1-identifier": "S-2"})
        self.assertFalse(Sample.objects.filter(identifier="S-2").exists())

    def test_add_with_the_project_permission(self) -> None:
        self._grant("add")
        response = self._save_samples(2, **{"1-identifier": "S-2"})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Sample.objects.filter(identifier="S-2").exists())

    def test_role_is_still_required(self) -> None:
        self._grant("add", "delete")
        self.user.groups.clear()
        give_role(self.user, "Researcher")
        self._save_samples(1, **{"0-DELETE": "on"})
        self.assertTrue(Sample.objects.filter(pk=self.sample.pk).exists())


class InlineWiringTest(TestCase):
    """Every inline of a project-scoped admin uses the mixin."""

    def test_inlines_of_project_scoped_admins_use_the_mixin(self) -> None:
        checked = []
        for model, model_admin in admin.site._registry.items():
            if not isinstance(model_admin, _PROJECT_MIXINS):
                continue
            for inline in model_admin.inlines:
                # The custody history is append-only and refuses add and
                # delete for everyone (#360).
                if issubclass(inline, CustodyHistoryInline):
                    continue
                checked.append(inline.__name__)
                for name in ("has_add_permission", "has_delete_permission"):
                    self.assertIs(
                        getattr(inline, name),
                        getattr(ProjectInlinePermissionMixin, name),
                        f"{inline.__name__}.{name} on {model._meta.label}",
                    )
        self.assertGreaterEqual(len(set(checked)), 6, checked)

    def test_project_is_found_from_a_nested_parent(self) -> None:
        """A photo hangs on a layer, which reaches its project by location."""
        project = Project.objects.create(title="P", label="P")
        location = Location.objects.create(identifier="L-1", project=project)
        layer = Layer.objects.create(location=location, identifier="1")
        user = give_role(
            User.objects.create_user(username="inline_photo", is_staff=True)
        )
        request = RequestFactory().get("/")
        request.user = user
        layer_admin = admin.site._registry[Layer]
        photo_inline = layer_admin.get_inline_instances(request)[0]
        self.assertFalse(photo_inline.has_delete_permission(request, layer))
        assign_perm("delete_project", user, project)
        request.user = User.objects.get(pk=user.pk)
        self.assertTrue(photo_inline.has_delete_permission(request, layer))
