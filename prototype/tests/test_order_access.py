"""Tests for access to samples through orders (#363).

The assignees of an open order work on its samples without being members
of the samples' projects. Covers when the access starts and ends, what the
sample admin shows and lets them change, subsamples, measurements, raw
measurements, the API, and that members and superusers keep their access
as before. Also pins what the role "Researcher" allows without a project.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar, cast

from django.contrib import admin as django_admin
from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, TestCase
from django.urls import reverse
from django.utils.datastructures import MultiValueDict
from guardian.shortcuts import assign_perm

from analysis.admin import RawMeasurementAdminForm
from analysis.models import GenericMeasurement, Parameter, RawMeasurement
from bibliography.models import Author, Reference
from field_data.models import Location, Sample
from field_data.tests.test_admin_reparenting import _form_post_data
from laboratory.models import Device, Method
from logistics.models import Order, OrderItem
from prototype.access import (
    accessible_samples,
    has_order_access,
    order_samples,
)
from prototype.models import Organisation, Project, Researcher
from prototype.tests.roles import give_role

if TYPE_CHECKING:
    from prototype.mixins import AuthenticatedHttpRequest

# Distinctive coordinates, so that a test can look for them in a page.
EASTING = 7.123456
NORTHING = 50.987654


def _user(username: str, role: str | None = "Researcher") -> User:
    user = User.objects.create_user(username=username, is_staff=True)
    return give_role(user, role) if role else user


def _member(username: str, project: Project) -> User:
    user = _user(username)
    for perm in ("view_project", "add_project", "change_project"):
        assign_perm(perm, user, project)
    return user


class _Setup(TestCase):
    """A project with two samples; one of them is in an open order.

    The assignee is a researcher with a login and the role "Researcher",
    but no member of the project.
    """

    project: ClassVar[Project]
    location: ClassVar[Location]
    sample: ClassVar[Sample]
    other_sample: ClassVar[Sample]
    member: ClassVar[User]
    assignee: ClassVar[User]
    worker: ClassVar[Researcher]
    order: ClassVar[Order]
    lab: ClassVar[Organisation]

    @classmethod
    def setUpTestData(cls) -> None:
        cls.project = Project.objects.create(
            title="Dunes", label="DUN", status="ACTIVE"
        )
        cls.location = Location.objects.create(
            identifier="DUN_PIT",
            data_source="internal",
            project=cls.project,
            easting=EASTING,
            northing=NORTHING,
            srid=4326,
        )
        cls.sample = Sample.objects.create(
            identifier="DUN_1", project=cls.project, location=cls.location
        )
        cls.other_sample = Sample.objects.create(
            identifier="DUN_2", project=cls.project, location=cls.location
        )
        cls.member = _member("oa_member", cls.project)
        cls.assignee = _user("oa_assignee")
        cls.worker = Researcher.objects.create(
            family_name="Worker", user=cls.assignee
        )
        cls.lab = Organisation.objects.create(name="OSL lab", kind="lab")
        cls.order = cls.make_order("OA-1", cls.sample)

    @classmethod
    def make_order(
        cls, reference: str, sample: Sample, status: str = Order.OPEN
    ) -> Order:
        order = Order.objects.create(
            reference=reference,
            direction=Order.INTERNAL_HANDOVER,
            responsible=Researcher.objects.get_or_create(
                family_name="Boss"
            )[0],
        )
        order.assignees.add(cls.worker)
        OrderItem.objects.create(order=order, sample=sample)
        if status != order.status:
            order.status = status
            order.save()
        return order

    def close(self, order: Order, status: str = Order.COMPLETED) -> None:
        if status == Order.COMPLETED:
            # An order is completed only with no open items (#365).
            OrderItem.objects.filter(order=order).update(
                item_status=OrderItem.DONE
            )
        order.status = status
        order.save()

    def request(self, user: User, path: str = "/") -> AuthenticatedHttpRequest:
        request = RequestFactory().get(path)
        request.user = user
        return cast("AuthenticatedHttpRequest", request)


class OrderSamplesTest(_Setup):
    """Who gets access, and when it ends."""

    def test_assignee_of_an_open_order_gets_its_samples(self) -> None:
        self.assertEqual(list(order_samples(self.assignee)), [self.sample])

    def test_draft_order_gives_nothing(self) -> None:
        self.make_order("OA-2", self.other_sample, status=Order.DRAFT)
        self.assertNotIn(self.other_sample, order_samples(self.assignee))

    def test_access_ends_when_the_order_is_completed(self) -> None:
        self.close(self.order)
        self.assertFalse(order_samples(self.assignee).exists())

    def test_access_ends_when_the_order_is_cancelled(self) -> None:
        self.close(self.order, Order.CANCELLED)
        self.assertFalse(order_samples(self.assignee).exists())

    def test_with_two_orders_access_ends_with_the_last(self) -> None:
        second = self.make_order("OA-2", self.sample)
        self.close(self.order)
        self.assertIn(self.sample, order_samples(self.assignee))
        self.close(second)
        self.assertNotIn(self.sample, order_samples(self.assignee))

    def test_researcher_without_login_gives_nobody_access(self) -> None:
        nobody = Researcher.objects.create(family_name="Offline")
        self.order.assignees.set([nobody])
        stranger = _user("oa_stranger")
        self.assertFalse(order_samples(stranger).exists())
        self.assertFalse(order_samples(self.assignee).exists())

    def test_other_users_get_nothing(self) -> None:
        self.assertFalse(order_samples(_user("oa_other")).exists())

    def test_accessible_samples_join_projects_and_orders(self) -> None:
        self.assertEqual(
            set(accessible_samples(self.assignee)), {self.sample}
        )
        self.assertEqual(
            set(accessible_samples(self.member)),
            {self.sample, self.other_sample},
        )

    def test_the_role_is_still_needed(self) -> None:
        without_role = _user("oa_norole", role=None)
        self.order.assignees.add(
            Researcher.objects.create(family_name="Norole", user=without_role)
        )
        self.assertFalse(has_order_access(without_role, self.sample, "view"))
        self.assertTrue(has_order_access(self.assignee, self.sample, "view"))

    def test_deleting_is_never_allowed(self) -> None:
        self.assertFalse(
            has_order_access(self.assignee, self.sample, "delete")
        )


class SampleAdminTest(_Setup):
    """The sample admin for an assignee."""

    def setUp(self) -> None:
        self.client.force_login(self.assignee)
        self.admin = cast("Any", django_admin.site._registry[Sample])

    def change_url(self, sample: Sample) -> str:
        return reverse("admin:field_data_sample_change", args=[sample.pk])

    def test_changelist_shows_only_the_order_sample(self) -> None:
        response = self.client.get(reverse("admin:field_data_sample_changelist"))
        self.assertEqual(response.status_code, 200)
        shown = list(response.context["cl"].result_list)
        self.assertEqual(shown, [self.sample])

    def test_change_form_names_the_location_without_coordinates(
        self,
    ) -> None:
        response = self.client.get(self.change_url(self.sample))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "DUN_PIT")
        self.assertContains(response, "DUN<")
        for value in (EASTING, NORTHING):
            self.assertNotContains(response, str(value))
        location_url = reverse(
            "admin:field_data_location_change", args=[self.location.pk]
        )
        self.assertNotContains(response, location_url)

    def test_only_the_preparation_state_is_editable(self) -> None:
        readonly = self.admin.get_readonly_fields(
            self.request(self.assignee), self.sample
        )
        self.assertIn("identifier", readonly)
        self.assertNotIn("preparation_state", readonly)

    def test_saving_changes_the_preparation_state_only(self) -> None:
        url = self.change_url(self.sample)
        data = _form_post_data(
            self.client.get(url),
            {"preparation_state": Sample.PREPARED, "identifier": "HACKED"},
        )
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 302)
        self.sample.refresh_from_db()
        self.assertEqual(self.sample.preparation_state, Sample.PREPARED)
        self.assertEqual(self.sample.identifier, "DUN_1")

    def test_other_samples_of_the_project_stay_hidden(self) -> None:
        response = self.client.get(self.change_url(self.other_sample))
        self.assertEqual(response.status_code, 302)

    def test_project_and_location_pages_stay_closed(self) -> None:
        for url in (
            reverse("admin:prototype_project_change", args=[self.project.pk]),
            reverse(
                "admin:field_data_location_change", args=[self.location.pk]
            ),
        ):
            response = self.client.get(url)
            self.assertNotEqual(response.status_code, 200, url)

    def test_sample_cannot_be_deleted(self) -> None:
        self.assertFalse(
            self.admin.has_delete_permission(
                self.request(self.assignee), self.sample
            )
        )

    def test_preparation_state_action_works_through_the_order(self) -> None:
        response = self.client.post(
            reverse("admin:field_data_sample_changelist"),
            {
                "action": "set_preparation_state",
                ACTION_CHECKBOX_NAME: [self.sample.pk],
                "_apply_preparation": "1",
                "preparation_state": Sample.IN_PREPARATION,
            },
        )
        self.assertEqual(response.status_code, 302)
        self.sample.refresh_from_db()
        self.assertEqual(self.sample.preparation_state, Sample.IN_PREPARATION)

    def test_custody_actions_and_tags_follow_the_rules(self) -> None:
        request = self.request(self.assignee)
        queryset = Sample.objects.filter(pk=self.sample.pk)
        # Custody actions check has_change_permission per sample.
        self.assertTrue(self.admin.has_change_permission(request, self.sample))
        # Tags and moves need the project.
        self.assertFalse(self.admin._changeable(request, queryset).exists())
        self.assertTrue(
            self.admin._changeable(
                request, queryset, through_orders=True
            ).exists()
        )

    def test_access_ends_with_the_order(self) -> None:
        self.close(self.order)
        response = self.client.get(self.change_url(self.sample))
        self.assertEqual(response.status_code, 302)


class SubsampleTest(_Setup):
    """Assignees add subsamples of the order's samples."""

    def setUp(self) -> None:
        self.client.force_login(self.assignee)
        self.url = (
            reverse("admin:field_data_sample_add") + f"?parent={self.sample.pk}"
        )

    def post(self, identifier: str) -> Any:  # noqa: ANN401  # test client response
        data = _form_post_data(
            self.client.get(self.url),
            {"parent": self.sample.pk, "identifier": identifier},
        )
        return self.client.post(self.url, data)

    def test_subsample_takes_the_parent_and_joins_the_order(self) -> None:
        response = self.post("DUN_1a")
        self.assertEqual(response.status_code, 302)
        sub = Sample.objects.get(identifier="DUN_1a")
        self.assertEqual(sub.parent, self.sample)
        self.assertEqual(sub.project, self.project)
        self.assertEqual(sub.location, self.location)
        self.assertTrue(
            OrderItem.objects.filter(order=self.order, sample=sub).exists()
        )
        self.assertIn(sub, order_samples(self.assignee))

    def test_form_hides_project_and_location(self) -> None:
        form = self.client.get(self.url).context["adminform"].form
        self.assertNotIn("project", form.fields)
        self.assertNotIn("location", form.fields)
        self.assertEqual(
            list(form.fields["parent"].queryset), [self.sample]
        )

    def test_identifier_in_use_is_refused(self) -> None:
        response = self.post("DUN_2")
        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "identifier", response.context["adminform"].form.errors
        )

    def test_other_samples_are_no_parents(self) -> None:
        data = _form_post_data(
            self.client.get(self.url),
            {"parent": self.other_sample.pk, "identifier": "DUN_2a"},
        )
        response = self.client.post(self.url, data)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Sample.objects.filter(identifier="DUN_2a").exists())


class _MeasurementSetup(_Setup):
    method: ClassVar[Method]
    parameter: ClassVar[Parameter]

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.method = Method.objects.create(name="OA Method", category="CHEM")
        cls.parameter = Parameter.objects.create(
            name="Silicon", token="Si", unit="mg/kg"
        )

    def measure(self, sample: Sample, by: User | None = None) -> Any:
        measurement = GenericMeasurement.objects.create(
            sample=sample,
            method=self.method,
            parameter=self.parameter,
            value=1.0,
        )
        if by is not None:
            GenericMeasurement.objects.filter(pk=measurement.pk).update(
                created_by=by
            )
            measurement.refresh_from_db()
        return measurement


class MeasurementAdminTest(_MeasurementSetup):
    """Measurements of the order's samples."""

    def setUp(self) -> None:
        self.admin = cast(
            "Any", django_admin.site._registry[GenericMeasurement]
        )
        self.req = self.request(self.assignee)

    def test_assignee_sees_measurements_of_order_samples_only(self) -> None:
        mine = self.measure(self.sample)
        hidden = self.measure(self.other_sample)
        visible = set(self.admin.get_queryset(self.req))
        self.assertIn(mine, visible)
        self.assertNotIn(hidden, visible)

    def test_assignee_may_add_for_order_samples(self) -> None:
        self.assertTrue(self.admin.has_add_permission(self.req))
        field = GenericMeasurement._meta.get_field("sample")
        formfield = self.admin.formfield_for_foreignkey(field, self.req)
        self.assertEqual(list(formfield.queryset), [self.sample])

    def test_assignee_changes_only_own_measurements(self) -> None:
        own = self.measure(self.sample, by=self.assignee)
        foreign = self.measure(self.sample, by=self.member)
        self.assertTrue(self.admin.has_change_permission(self.req, own))
        self.assertFalse(self.admin.has_change_permission(self.req, foreign))
        self.assertTrue(self.admin.has_view_permission(self.req, foreign))

    def test_assignee_never_deletes(self) -> None:
        own = self.measure(self.sample, by=self.assignee)
        self.assertFalse(self.admin.has_delete_permission(self.req, own))

    def test_access_ends_with_the_order(self) -> None:
        own = self.measure(self.sample, by=self.assignee)
        self.close(self.order)
        self.assertFalse(self.admin.has_view_permission(self.req, own))
        self.assertFalse(self.admin.has_add_permission(self.req))


class RawMeasurementTest(_MeasurementSetup):
    """Raw measurements take their project from the samples."""

    device: ClassVar[Device]

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.device = Device.objects.create(name="OA Device")

    def raw(self, *samples: Sample) -> RawMeasurement:
        raw = RawMeasurement.objects.create(
            project=self.project,
            device=self.device,
            researcher=self.worker,
            file=SimpleUploadedFile("oa.txt", b"data"),
        )
        raw.sample.set(samples)
        return raw

    def form(self, *samples: Sample) -> RawMeasurementAdminForm:
        form_class = type(
            "Form", (RawMeasurementAdminForm,), {"user": self.assignee}
        )
        return form_class(
            data={
                "sample": [s.pk for s in samples],
                "device": self.device.pk,
                "researcher": self.worker.pk,
            },
            files=MultiValueDict(
                {"file": [SimpleUploadedFile("oa.txt", b"data")]}
            ),
        )

    def test_only_raw_measurements_of_order_samples_are_visible(self) -> None:
        own = self.raw(self.sample)
        mixed = self.raw(self.sample, self.other_sample)
        admin = cast("Any", django_admin.site._registry[RawMeasurement])
        visible = set(admin.get_queryset(self.request(self.assignee)))
        self.assertIn(own, visible)
        self.assertNotIn(mixed, visible)

    def test_project_comes_from_the_samples(self) -> None:
        form = self.form(self.sample)
        form.fields["project"].required = False
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["project"], self.project)

    def test_samples_outside_the_orders_are_refused(self) -> None:
        form = self.form(self.other_sample)
        form.fields["project"].required = False
        self.assertFalse(form.is_valid())
        self.assertIn("sample", form.errors)

    def test_samples_of_two_projects_are_refused(self) -> None:
        elsewhere = Project.objects.create(
            title="Loess", label="LOE", status="ACTIVE"
        )
        far = Sample.objects.create(identifier="LOE_1", project=elsewhere)
        self.make_order("OA-2", far)
        form = self.form(self.sample, far)
        form.fields["project"].required = False
        self.assertFalse(form.is_valid())
        self.assertIn("sample", form.errors)

    def test_add_form_hides_the_project(self) -> None:
        admin = cast("Any", django_admin.site._registry[RawMeasurement])
        self.assertIn(
            "project", admin.get_exclude(self.request(self.assignee))
        )
        self.assertNotIn(
            "project", admin.get_exclude(self.request(self.member))
        )


class ApiTest(_MeasurementSetup):
    """The API applies the same rules."""

    def setUp(self) -> None:
        self.client.force_login(self.assignee)

    def ids(self, url: str) -> set[int]:
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, url)
        payload = response.json()
        rows = payload.get("results", payload)
        if isinstance(rows, dict):
            rows = rows.get("features", [])
        return {row["id"] for row in rows}

    def test_samples_list_and_detail(self) -> None:
        self.assertEqual(self.ids("/api/v1/samples/"), {self.sample.pk})
        response = self.client.get(f"/api/v1/samples/{self.sample.pk}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["location_name"], "DUN_PIT")
        self.assertNotIn(str(NORTHING), response.content.decode())
        other = self.client.get(f"/api/v1/samples/{self.other_sample.pk}/")
        self.assertEqual(other.status_code, 404)

    def test_locations_stay_closed(self) -> None:
        response = self.client.get(f"/api/v1/locations/{self.location.pk}/")
        self.assertEqual(response.status_code, 404)

    def test_measurements_of_order_samples(self) -> None:
        mine = self.measure(self.sample)
        self.measure(self.other_sample)
        self.assertEqual(
            self.ids("/api/v1/generic-measurements/"), {mine.pk}
        )

    def test_raw_measurements_of_order_samples(self) -> None:
        device = Device.objects.create(name="OA API Device")
        own = RawMeasurement.objects.create(
            project=self.project,
            device=device,
            researcher=self.worker,
            file=SimpleUploadedFile("oa.txt", b"data"),
        )
        own.sample.set([self.sample])
        self.assertEqual(self.ids("/api/v1/raw-measurements/"), {own.pk})
        own.sample.add(self.other_sample)
        self.assertEqual(self.ids("/api/v1/raw-measurements/"), set())

    def test_access_ends_with_the_order(self) -> None:
        self.close(self.order)
        self.assertEqual(self.ids("/api/v1/samples/"), set())


class UnchangedAccessTest(_Setup):
    """Members and superusers keep their access as before."""

    def test_member_sees_every_sample_and_the_full_form(self) -> None:
        self.client.force_login(self.member)
        response = self.client.get(reverse("admin:field_data_sample_changelist"))
        self.assertEqual(
            set(response.context["cl"].result_list),
            {self.sample, self.other_sample},
        )
        admin = cast("Any", django_admin.site._registry[Sample])
        request = self.request(self.member)
        self.assertFalse(admin.is_order_only(request, self.sample))
        self.assertNotIn(
            "identifier", admin.get_readonly_fields(request, self.sample)
        )

    def test_member_who_is_also_assignee_keeps_the_full_form(self) -> None:
        self.order.assignees.add(
            Researcher.objects.create(family_name="Member", user=self.member)
        )
        admin = cast("Any", django_admin.site._registry[Sample])
        self.assertFalse(
            admin.is_order_only(self.request(self.member), self.sample)
        )

    def test_superuser_is_never_order_only(self) -> None:
        boss = User.objects.create_superuser(username="oa_root")
        admin = cast("Any", django_admin.site._registry[Sample])
        self.assertFalse(admin.is_order_only(self.request(boss), self.sample))
        self.client.force_login(boss)
        response = self.client.get(reverse("admin:field_data_sample_add"))
        self.assertIn("project", response.context["adminform"].form.fields)


class ResearcherRoleWithoutProjectTest(TestCase):
    """The role "Researcher" alone grants nothing beyond literature reading."""

    researcher: ClassVar[User]
    literature: ClassVar[Location]

    @classmethod
    def setUpTestData(cls) -> None:
        cls.researcher = _user("oa_lonely")
        author = Author.objects.create(last_name="Lit", first_name="A")
        reference = Reference.objects.create(
            title="Dune paper", lead_author=author, abstract="x", type="Paper"
        )
        cls.literature = Location.objects.create(
            identifier="LIT_PIT",
            data_source="literature",
            reference=reference,
            easting=5.0,
            northing=45.0,
        )

    def setUp(self) -> None:
        request = RequestFactory().get("/")
        request.user = self.researcher
        self.req = cast("AuthenticatedHttpRequest", request)

    def test_literature_locations_are_read_only(self) -> None:
        admin = cast("Any", django_admin.site._registry[Location])
        self.assertIn(self.literature, admin.get_queryset(self.req))
        self.assertTrue(admin.has_view_permission(self.req, self.literature))
        self.assertFalse(
            admin.has_change_permission(self.req, self.literature)
        )
        self.assertFalse(
            admin.has_delete_permission(self.req, self.literature)
        )

    def test_nothing_can_be_added(self) -> None:
        for model in (Location, Sample, GenericMeasurement, RawMeasurement):
            admin = cast("Any", django_admin.site._registry[model])
            self.assertFalse(admin.has_add_permission(self.req), model)

    def test_no_project_data_is_visible(self) -> None:
        project = Project.objects.create(
            title="Closed", label="CLO", status="ACTIVE"
        )
        Sample.objects.create(identifier="CLO_1", project=project)
        admin = cast("Any", django_admin.site._registry[Sample])
        self.assertFalse(admin.get_queryset(self.req).exists())
