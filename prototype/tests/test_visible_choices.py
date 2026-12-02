"""Filters and select fields list only records the user can view.

Instead of naming the affected fields, these tests open every admin page a
project member can reach and look for records of another project, so that a
new field or filter is covered as well.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.contrib import admin
from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.core.files.uploadedfile import SimpleUploadedFile
from django.forms import ModelChoiceField
from django.test import RequestFactory, TestCase
from django.urls import reverse
from guardian.shortcuts import assign_perm

from analysis.models import RawMeasurement
from field_data.models import (
    Campaign,
    Layer,
    Location,
    Sample,
    Site,
    StudyArea,
    Tag,
    Transect,
)
from laboratory.models import Device
from prototype.models import Project, Researcher
from prototype.tests.roles import give_role
from raster_data.models import RasterScene

if TYPE_CHECKING:
    from django.db.models import Model


def _project_records(name: str) -> list[Model]:
    """Create a project called *name* with one record of each linked kind."""
    project = Project.objects.create(title=name, label=name)
    area = StudyArea.objects.create(label=name, project=project)
    campaign = Campaign.objects.create(label=name, project=project)
    location = Location.objects.create(identifier=name, project=project)
    return [
        project,
        area,
        campaign,
        location,
        Site.objects.create(label=name, study_area=area),
        Transect.objects.create(identifier=name, study_area=area),
        Layer.objects.create(identifier=1, location=location),
        Sample.objects.create(
            identifier=name, project=project, location=location
        ),
        *(
            Tag.objects.create(
                word=name,
                project=project,
                content_type=ContentType.objects.get_for_model(model),
            )
            for model in (Location, Sample, Layer, Site)
        ),
        RawMeasurement.objects.create(
            project=project,
            device=Device.objects.create(name="Device"),
            researcher=Researcher.objects.create(
                academic_rank="D", position="WiMa"
            ),
            file=SimpleUploadedFile(f"{name}.bin", b"raw"),
        ),
        RasterScene.objects.create(
            project=project, corpus_path=f"/corpus/{name}.tif"
        ),
    ]


class VisibleChoicesTest(TestCase):
    def setUp(self) -> None:
        self.own = _project_records("OWN")
        self.foreign = _project_records("FOREIGN")
        self.user = give_role(
            User.objects.create_user(username="choices", is_staff=True)
        )
        for action in ("view", "add", "change"):
            assign_perm(f"{action}_project", self.user, self.own[0])
        self.client.force_login(self.user)

    def test_no_page_names_records_of_another_project(self) -> None:
        opened = 0
        for model in admin.site._registry:
            opts = model._meta
            for page in ("changelist", "add"):
                url = reverse(f"admin:{opts.app_label}_{opts.model_name}_{page}")
                response = self.client.get(url)
                if response.status_code != 200:
                    continue
                opened += 1
                with self.subTest(url=url):
                    self.assertNotIn("FOREIGN", response.content.decode())
        self.assertGreater(opened, 40)

    def test_no_form_accepts_records_of_another_project(self) -> None:
        """Raw-id and autocomplete fields list nothing but accept any id."""
        request = RequestFactory().get("/")
        request.user = self.user
        for model, model_admin in admin.site._registry.items():
            form = model_admin.get_form(request, change=True)
            for name, field in form.base_fields.items():
                if not isinstance(field, ModelChoiceField):
                    continue
                assert field.queryset is not None
                with self.subTest(field=f"{model._meta.label}.{name}"):
                    choices = list(field.queryset.all())
                    self.assertEqual(
                        [obj for obj in self.foreign if obj in choices], []
                    )

    def test_values_of_the_edited_record_stay_selectable(self) -> None:
        location = next(obj for obj in self.own if isinstance(obj, Location))
        campaign = next(
            obj for obj in self.foreign if isinstance(obj, Campaign)
        )
        Location.objects.filter(pk=location.pk).update(campaign=campaign)
        response = self.client.get(
            reverse("admin:field_data_location_change", args=[location.pk])
        )
        choices = response.context["adminform"].form.fields["campaign"]
        self.assertIn(campaign, choices.queryset)

    def test_api_answers_in_json_only(self) -> None:
        response = self.client.get(
            "/api/v1/samples/", headers={"accept": "text/html,*/*"}
        )
        self.assertEqual(response["Content-Type"], "application/json")
        self.assertEqual(self.client.get("/api-auth/login/").status_code, 404)
        swagger = self.client.get(reverse("swagger-ui"))
        self.assertEqual(swagger.status_code, 200)
