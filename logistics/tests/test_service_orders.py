"""Tests for service projects and external clients (#364).

Covers the project kind, the service project an incoming order creates,
receiving samples from the client's identifiers, returning them, and the
export for the client.
"""

from __future__ import annotations

import importlib
import io
import unittest
import zipfile
from typing import Any, ClassVar, cast

from django.apps import apps
from django.contrib import admin as django_admin
from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, TestCase
from django.urls import reverse

from analysis.models import GenericMeasurement, Parameter
from field_data.models import Sample
from laboratory.models import Method
from logistics import choices, export
from logistics.models import CustodyEvent, Order, OrderItem, StorageLocation
from logistics.services import receive_samples, return_samples
from prototype.models import Organisation, Project, Researcher, ResearchGroup
from prototype.tests.roles import give_role


class ProjectKindTest(TestCase):
    """The kind of a project."""

    def test_service_project_is_never_public(self) -> None:
        project = Project(
            title="S", label="S", kind=Project.SERVICE, public=True
        )
        with self.assertRaises(ValidationError) as ctx:
            project.full_clean()
        self.assertIn("public", ctx.exception.message_dict)

    def test_migration_marks_the_shared_resources_project(self) -> None:
        shared = Project.objects.create(title="Shared Resources", label="SR")
        other = Project.objects.create(title="Dunes", label="DUN")
        migration = importlib.import_module(
            "prototype.migrations.0009_project_kind"
        )
        migration.mark_shared_projects(apps, None)
        shared.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual(shared.kind, Project.SHARED)
        self.assertEqual(other.kind, Project.RESEARCH)


class _Setup(TestCase):
    """A lab with its head, a responsible technician and a client."""

    head: ClassVar[Researcher]
    responsible: ClassVar[Researcher]
    lab: ClassVar[ResearchGroup]
    client_org: ClassVar[Organisation]
    client_person: ClassVar[Researcher]
    store: ClassVar[StorageLocation]

    @classmethod
    def setUpTestData(cls) -> None:
        head_user = give_role(
            User.objects.create_user(username="svc_head", is_staff=True),
            "Principal Investigator",
        )
        cls.head = Researcher.objects.create(
            family_name="Head", position="WiMa", user=head_user
        )
        tech_user = give_role(
            User.objects.create_user(username="svc_tech", is_staff=True),
            "Researcher",
        )
        cls.responsible = Researcher.objects.create(
            family_name="Tech", position="WiMa", user=tech_user
        )
        cls.lab = ResearchGroup.objects.create(
            label="Geochronology", head_of_group=cls.head
        )
        cls.client_org = Organisation.objects.create(
            name="University of Elsewhere", kind="university"
        )
        cls.client_person = Researcher.objects.create(
            family_name="Client", position="EX", organisation=cls.client_org
        )
        cls.store = StorageLocation.objects.create(
            code="RA", kind=StorageLocation.ROOM, label="Lab room"
        )

    def service_order(self, reference: str, **fields: object) -> Order:
        fields.setdefault("lab", self.lab)
        fields.setdefault("requested_by", self.client_person)
        return Order.objects.create(
            reference=reference,
            direction=Order.INCOMING_SERVICE,
            responsible=self.responsible,
            **fields,
        )


class ServiceOrderTest(_Setup):
    """An incoming order and its service project."""

    def test_order_creates_its_service_project(self) -> None:
        order = self.service_order("2026-031")
        project = order.project
        assert project is not None
        self.assertEqual(project.kind, Project.SERVICE)
        self.assertFalse(project.public)
        self.assertEqual(project.label, "2026-031")
        self.assertIn("Client", project.title)
        self.assertEqual(list(project.principal_investigator.all()), [self.head])
        self.assertEqual(
            set(project.members.all()),
            {self.head.user, self.responsible.user},
        )
        self.assertFalse(project.research_group.exists())
        tech = cast("User", self.responsible.user)
        self.assertTrue(tech.has_perm("prototype.view_project", project))

    def test_organisation_comes_from_the_client(self) -> None:
        order = self.service_order("2026-032")
        self.assertEqual(order.organisation, self.client_org)

    def test_given_project_is_kept(self) -> None:
        project = Project.objects.create(
            title="Old", label="OLD", kind=Project.SERVICE
        )
        order = self.service_order("2026-033", project=project)
        self.assertEqual(order.project, project)
        self.assertEqual(Project.objects.filter(kind="service").count(), 1)

    def test_lab_needs_a_head(self) -> None:
        headless = ResearchGroup.objects.create(label="Sedimentology")
        with self.assertRaises(ValidationError) as ctx:
            self.service_order("2026-034", lab=headless)
        self.assertIn("lab", ctx.exception.message_dict)
        self.assertFalse(Project.objects.exists())

    def test_client_is_external(self) -> None:
        with self.assertRaises(ValidationError) as ctx:
            self.service_order("2026-035", requested_by=self.responsible)
        self.assertIn("requested_by", ctx.exception.message_dict)

    def test_other_directions_create_no_project(self) -> None:
        Order.objects.create(
            reference="I-1",
            direction=Order.INTERNAL_HANDOVER,
            responsible=self.responsible,
        )
        self.assertFalse(Project.objects.exists())


class ReceiveTest(_Setup):
    """Samples from the client's identifiers."""

    def test_identifiers_become_samples_items_and_events(self) -> None:
        order = self.service_order("2026-040")
        result = receive_samples(order, ["S1", "", "S2", "S1"], self.store)
        self.assertEqual([s.identifier for s in result.created], ["S1", "S2"])
        for sample in result.created:
            self.assertEqual(sample.project, order.project)
            item = OrderItem.objects.get(order=order, sample=sample)
            self.assertEqual(item.external_id, sample.identifier)
            event = CustodyEvent.objects.get(sample=sample)
            self.assertEqual(event.kind, CustodyEvent.RECEIVED)
            self.assertEqual(event.organisation, self.client_org)
            self.assertEqual(event.to_storage, self.store)
            self.assertEqual(event.order_item, item)

    def test_existing_and_too_long_identifiers_are_skipped(self) -> None:
        order = self.service_order("2026-041")
        receive_samples(order, ["S1"], self.store)
        result = receive_samples(order, ["S1", "S2", "X" * 41], self.store)
        self.assertEqual([s.identifier for s in result.created], ["S2"])
        self.assertEqual(result.existing, ["S1"])
        self.assertEqual(result.too_long, ["X" * 41])

    def test_repeat_orders_reuse_identifiers(self) -> None:
        first = self.service_order("2026-042")
        second = self.service_order("2027-001")
        receive_samples(first, ["S1", "S2"], self.store)
        result = receive_samples(second, ["S1"], self.store)
        self.assertEqual(len(result.created), 1)
        self.assertEqual(Sample.objects.filter(identifier="S1").count(), 2)


class ReturnTest(_Setup):
    """Material goes back to the client."""

    def test_samples_are_returned_once(self) -> None:
        order = self.service_order("2026-050")
        receive_samples(order, ["S1", "S2"], self.store)
        self.assertEqual(return_samples(order), 2)
        for sample in Sample.objects.filter(project=order.project):
            self.assertEqual(sample.custody_status, choices.RETURNED_TO_OWNER)
        self.assertEqual(return_samples(order), 0)


class ExportTest(_Setup):
    """The client's data as a file."""

    def setUp(self) -> None:
        self.order = self.service_order("2026-060")
        receive_samples(self.order, ["S1"], self.store)
        sample = Sample.objects.get(project=self.order.project)
        GenericMeasurement.objects.create(
            sample=sample,
            method=Method.objects.create(name="SVC Method", category="CHEM"),
            parameter=Parameter.objects.create(
                name="Silicon", token="Si", unit="mg/kg"
            ),
            value=1.5,
        )
        Sample.objects.create(
            identifier="ELSEWHERE",
            project=Project.objects.create(title="Other", label="OTH"),
        )
        request = RequestFactory().get("/")
        request.user = User.objects.create_superuser(username="svc_root")
        self.request = request

    def test_zip_has_one_csv_per_table_with_rows(self) -> None:
        content, name, content_type = export.order_export(
            self.order, self.request, export.CSV
        )
        self.assertEqual(name, "2026-060.zip")
        self.assertEqual(content_type, "application/zip")
        archive = zipfile.ZipFile(io.BytesIO(content))
        self.assertEqual(
            sorted(archive.namelist()), ["generic.csv", "samples.csv"]
        )
        samples = archive.read("samples.csv").decode()
        self.assertIn("S1", samples)
        self.assertNotIn("ELSEWHERE", samples)

    @unittest.skipUnless(export.xlsx_available(), "openpyxl is not installed")
    def test_xlsx_has_a_sheet_per_table(self) -> None:
        import openpyxl  # noqa: PLC0415  # only with the optional package

        content, name, _ = export.order_export(
            self.order, self.request, export.XLSX
        )
        self.assertEqual(name, "2026-060.xlsx")
        book = openpyxl.load_workbook(io.BytesIO(content))
        self.assertEqual(book.sheetnames, ["samples", "generic"])


class OrderAdminActionsTest(_Setup):
    """The order actions and form in the admin."""

    def setUp(self) -> None:
        self.order = self.service_order("2026-070")
        self.client.force_login(cast("User", self.head.user))
        self.url = reverse("admin:logistics_order_changelist")

    def post(self, action: str, **data: Any) -> Any:  # noqa: ANN401  # test client response
        return self.client.post(
            self.url,
            {"action": action, ACTION_CHECKBOX_NAME: [self.order.pk], **data},
        )

    def test_receive_from_pasted_list(self) -> None:
        response = self.post(
            "receive_samples",
            _apply_receive="yes",
            identifiers="S1\nS2\n",
            to_storage=self.store.pk,
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(OrderItem.objects.filter(order=self.order).count(), 2)

    def test_receive_from_uploaded_file(self) -> None:
        upload = SimpleUploadedFile(
            "ids.csv", b"identifier,weight\nS7,1\nS8,2\n", "text/csv"
        )
        response = self.post(
            "receive_samples",
            _apply_receive="yes",
            file=upload,
            to_storage=self.store.pk,
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            sorted(OrderItem.objects.filter(order=self.order).values_list("external_id", flat=True)),
            ["S7", "S8"],
        )

    def test_receive_needs_identifiers(self) -> None:
        response = self.post(
            "receive_samples", _apply_receive="yes", to_storage=self.store.pk
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(OrderItem.objects.filter(order=self.order).exists())

    def test_user_who_may_not_manage_is_refused(self) -> None:
        self.client.force_login(cast("User", self.responsible.user))
        self.post(
            "receive_samples",
            _apply_receive="yes",
            identifiers="S1",
            to_storage=self.store.pk,
        )
        self.assertFalse(OrderItem.objects.filter(order=self.order).exists())

    def test_return_action(self) -> None:
        receive_samples(self.order, ["S1"], self.store)
        self.post("return_to_client")
        sample = Sample.objects.get(project=self.order.project)
        self.assertEqual(sample.custody_status, choices.RETURNED_TO_OWNER)

    def test_export_action_downloads_the_zip(self) -> None:
        receive_samples(self.order, ["S1"], self.store)
        response = self.post(
            "export_for_client", _apply_export="yes", format=export.CSV
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("2026-070.zip", response["Content-Disposition"])

    def test_filters_and_project_choices(self) -> None:
        order_admin = cast("Any", django_admin.site._registry[Order])
        filters = [f[0] for f in order_admin.list_filter]
        self.assertIn("requested_by", filters)
        self.assertIn("lab", filters)
        Project.objects.create(title="Research", label="RES")
        request = RequestFactory().get("/")
        request.user = User.objects.create_superuser(username="svc_root2")
        field = order_admin.formfield_for_foreignkey(
            Order._meta.get_field("project"), request
        )
        self.assertTrue(
            all(p.kind == Project.SERVICE for p in field.queryset)
        )
        client_field = order_admin.formfield_for_foreignkey(
            Order._meta.get_field("requested_by"), request
        )
        self.assertEqual(list(client_field.queryset), [self.client_person])
