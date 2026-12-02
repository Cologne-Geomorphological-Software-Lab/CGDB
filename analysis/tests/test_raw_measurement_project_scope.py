"""RawMeasurementAdmin must check the measurement's project, not only the role.

RawMeasurement.sample is a many-to-many field, so the old project_path
"sample__location__project" never reached a project: the object checks fell
back to the role permission alone. A Researcher who could only *view*
another project could then change and delete its raw measurements.
"""

from django.contrib import admin
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, TestCase
from django.urls import reverse
from guardian.shortcuts import assign_perm

from analysis.models import RawMeasurement
from field_data.models import Sample
from laboratory.models import Device
from prototype.models import Project, Researcher
from prototype.tests.roles import give_role


class RawMeasurementProjectScopeTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.project = Project.objects.create(title="P", label="P")
        cls.raw = RawMeasurement.objects.create(
            project=cls.project,
            device=Device.objects.create(name="RM device"),
            researcher=Researcher.objects.create(
                academic_rank="D", position="WiMa"
            ),
            file=SimpleUploadedFile("raw.bin", b"raw"),
        )
        cls.viewing_researcher = give_role(
            User.objects.create_user(
                username="rm_view_only", password="pw", is_staff=True
            ),
            "Researcher",
        )
        assign_perm("view_project", cls.viewing_researcher, cls.project)
        cls.editing_researcher = give_role(
            User.objects.create_user(
                username="rm_editor", password="pw", is_staff=True
            ),
            "Researcher",
        )
        for perm in ("view_project", "change_project"):
            assign_perm(perm, cls.editing_researcher, cls.project)

    def _request(self, user):
        request = RequestFactory().get("/")
        request.user = user
        return request

    def test_view_only_member_cannot_change_or_delete(self):
        raw_admin = admin.site._registry[RawMeasurement]
        request = self._request(self.viewing_researcher)
        self.assertTrue(raw_admin.has_view_permission(request, self.raw))
        self.assertFalse(raw_admin.has_change_permission(request, self.raw))
        self.assertFalse(raw_admin.has_delete_permission(request, self.raw))

    def test_member_with_change_permission_can_change(self):
        raw_admin = admin.site._registry[RawMeasurement]
        request = self._request(self.editing_researcher)
        self.assertTrue(raw_admin.has_change_permission(request, self.raw))


class RawMeasurementFormTest(TestCase):
    """Project members can add and edit raw measurements in the admin."""

    def setUp(self):
        self.project = Project.objects.create(title="Own", label="RMO")
        self.other_project = Project.objects.create(title="Other", label="RMX")
        self.sample = Sample.objects.create(
            identifier="OWN-SAMPLE", project=self.project
        )
        self.other_sample = Sample.objects.create(
            identifier="OTHER-SAMPLE", project=self.other_project
        )
        self.device = Device.objects.create(name="RM device")
        self.researcher = Researcher.objects.create(
            academic_rank="D", position="WiMa"
        )
        user = give_role(
            User.objects.create_user(username="rm_form", is_staff=True),
            "Researcher",
        )
        for perm in ("view_project", "add_project", "change_project"):
            assign_perm(perm, user, self.project)
        self.client.force_login(user)
        self.add_url = reverse("admin:analysis_rawmeasurement_add")

    def _add(self, project, sample):
        return self.client.post(
            self.add_url,
            {
                "project": project.pk,
                "sample": [sample.pk],
                "device": self.device.pk,
                "researcher": self.researcher.pk,
                "file": SimpleUploadedFile("raw.bin", b"raw"),
                "description": "",
            },
        )

    def test_add_form_offers_only_visible_projects_and_samples(self):
        response = self.client.get(self.add_url)
        self.assertEqual(response.status_code, 200)
        fields = response.context["adminform"].form.fields
        self.assertEqual(list(fields["project"].queryset), [self.project])
        self.assertEqual(list(fields["sample"].queryset), [self.sample])

    def test_member_can_add_a_measurement(self):
        self.assertEqual(
            self._add(self.project, self.sample).status_code, 302
        )
        raw = RawMeasurement.objects.get()
        self.assertEqual(list(raw.sample.all()), [self.sample])
        change_url = reverse(
            "admin:analysis_rawmeasurement_change", args=[raw.pk]
        )
        self.assertEqual(self.client.get(change_url).status_code, 200)

    def test_other_projects_are_rejected(self):
        response = self._add(self.other_project, self.other_sample)
        self.assertEqual(response.status_code, 200)
        errors = response.context["adminform"].form.errors
        self.assertIn("project", errors)
        self.assertIn("sample", errors)
        self.assertFalse(RawMeasurement.objects.exists())
