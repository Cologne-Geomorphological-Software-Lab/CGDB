"""Tests for outgoing orders to an external lab (#365).

Covers shipping, the lab's numbers from a pasted list, returned material,
the admin actions for all three, the "Open items" column, the rule that
an order is completed only without open items, and matching a radiocarbon
import to the samples of an order by the lab's numbers.
"""

from __future__ import annotations

from typing import Any, ClassVar

from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from guardian.shortcuts import assign_perm

from analysis.models import RadiocarbonDating
from field_data.models import Sample
from logistics import choices
from logistics.models import CustodyEvent, Order, OrderItem, StorageLocation
from logistics.outgoing import (
    parse_lab_numbers,
    receive_returned,
    set_lab_numbers,
    ship_samples,
)
from prototype.models import Organisation, Project, Researcher
from prototype.tests.roles import give_role


class _Setup(TestCase):
    """A project member, an external lab and an open outgoing order."""

    project: ClassVar[Project]
    other: ClassVar[Project]
    lab: ClassVar[Organisation]
    member: ClassVar[User]
    boss: ClassVar[Researcher]
    store: ClassVar[StorageLocation]

    @classmethod
    def setUpTestData(cls) -> None:
        cls.project = Project.objects.create(
            title="Main", label="MAIN", status="ACTIVE"
        )
        cls.other = Project.objects.create(
            title="Other", label="OTH", status="ACTIVE"
        )
        cls.lab = Organisation.objects.create(name="Poznań", kind="lab")
        cls.member = give_role(
            User.objects.create_user(username="out_member", is_staff=True),
            "Researcher",
        )
        for perm in ("view_project", "add_project", "change_project"):
            assign_perm(perm, cls.member, cls.project)
        cls.boss = Researcher.objects.create(
            family_name="Boss", user=cls.member
        )
        cls.store = StorageLocation.objects.create(
            code="RA", kind=StorageLocation.ROOM, label="Lab room"
        )

    def setUp(self) -> None:
        self.s1 = Sample.objects.create(identifier="S1", project=self.project)
        self.s2 = Sample.objects.create(identifier="S2", project=self.project)
        self.order = Order.objects.create(
            reference="2026-080",
            direction=Order.OUTGOING_EXTERNAL,
            organisation=self.lab,
            responsible=self.boss,
            status=Order.OPEN,
        )
        self.i1 = OrderItem.objects.create(order=self.order, sample=self.s1)
        self.i2 = OrderItem.objects.create(order=self.order, sample=self.s2)

    def status_of(self, sample: Sample) -> str:
        status: str = Sample.objects.get(pk=sample.pk).custody_status
        return status


class ShipTest(_Setup):
    """Shipping records where the samples are."""

    def test_samples_are_at_the_lab(self) -> None:
        result = ship_samples(self.order, by=self.boss)
        self.assertEqual(result.shipped, 2)
        self.assertEqual(self.status_of(self.s1), choices.AT_EXTERNAL)
        event = CustodyEvent.objects.get(sample=self.s1)
        self.assertEqual(event.kind, CustodyEvent.SHIPPED)
        self.assertEqual(event.organisation, self.lab)
        self.assertEqual(event.order_item, self.i1)

    def test_samples_out_or_gone_are_skipped(self) -> None:
        Sample.objects.filter(pk=self.s2.pk).update(
            custody_status=choices.DISPOSED
        )
        ship_samples(self.order)
        result = ship_samples(self.order)
        self.assertEqual(result.shipped, 0)
        self.assertEqual(sorted(result.skipped), ["S1", "S2"])
        self.assertEqual(CustodyEvent.objects.count(), 1)


class LabNumbersTest(_Setup):
    """The lab's numbers come from a pasted list."""

    def test_separators(self) -> None:
        pairs, malformed = parse_lab_numbers(
            "S1\tPoz-1\nS2; Poz-2\n\nS3,Poz-3\nS4\n"
        )
        self.assertEqual(
            pairs, [("S1", "Poz-1"), ("S2", "Poz-2"), ("S3", "Poz-3")]
        )
        self.assertEqual(malformed, ["S4"])

    def test_numbers_are_stored_and_problems_reported(self) -> None:
        other = Sample.objects.create(identifier="S1", project=self.other)
        OrderItem.objects.create(order=self.order, sample=other)
        result = set_lab_numbers(self.order, "S2\tPoz-2\nS1\tPoz-1\nS9\tX\nS7")
        self.assertEqual(result.updated, 1)
        self.assertEqual(result.ambiguous, ["S1"])
        self.assertEqual(result.unknown, ["S9"])
        self.assertEqual(result.malformed, ["S7"])
        self.i2.refresh_from_db()
        self.assertEqual(self.i2.external_id, "Poz-2")


class ReturnedTest(_Setup):
    """Returned material goes back into storage."""

    def test_returned_samples_are_in_storage(self) -> None:
        ship_samples(self.order)
        count = receive_returned(self.order, [self.i1], self.store)
        self.assertEqual(count, 1)
        self.assertEqual(self.status_of(self.s1), choices.IN_STORAGE)
        self.assertEqual(self.status_of(self.s2), choices.AT_EXTERNAL)
        event = CustodyEvent.objects.get(
            sample=self.s1, kind=CustodyEvent.RECEIVED
        )
        self.assertEqual(event.organisation, self.lab)
        self.assertEqual(event.to_storage, self.store)


class CompletionTest(_Setup):
    """An order is completed only when no item is open."""

    def test_open_items_block_completion(self) -> None:
        self.order.status = Order.COMPLETED
        with self.assertRaises(ValidationError) as ctx:
            self.order.save()
        self.assertIn("S1, S2", ctx.exception.message_dict["status"][0])

    def test_finished_items_allow_completion(self) -> None:
        OrderItem.objects.filter(pk=self.i1.pk).update(
            item_status=OrderItem.DONE
        )
        OrderItem.objects.filter(pk=self.i2.pk).update(
            item_status=OrderItem.NOT_MEASURABLE
        )
        self.order.status = Order.COMPLETED
        self.order.save()

    def test_cancelling_is_not_blocked(self) -> None:
        self.order.status = Order.CANCELLED
        self.order.save()


class OutgoingActionsTest(_Setup):
    """The order actions in the admin."""

    def setUp(self) -> None:
        super().setUp()
        self.client.force_login(self.member)
        self.url = reverse("admin:logistics_order_changelist")

    def post(self, action: str, **data: Any) -> Any:  # noqa: ANN401  # test client response
        return self.client.post(
            self.url,
            {"action": action, ACTION_CHECKBOX_NAME: [self.order.pk], **data},
        )

    def test_ship_action(self) -> None:
        response = self.post("ship_samples")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.status_of(self.s1), choices.AT_EXTERNAL)

    def test_ship_needs_an_open_order(self) -> None:
        Order.objects.filter(pk=self.order.pk).update(status=Order.DRAFT)
        self.post("ship_samples")
        self.assertFalse(CustodyEvent.objects.exists())

    def test_set_lab_numbers_action(self) -> None:
        page = self.post("set_lab_numbers")
        self.assertEqual(page.status_code, 200)
        response = self.post(
            "set_lab_numbers", _apply_numbers="yes", numbers="S1\tPoz-1"
        )
        self.assertEqual(response.status_code, 302)
        self.i1.refresh_from_db()
        self.assertEqual(self.i1.external_id, "Poz-1")

    def test_record_returned_offers_the_samples_at_the_lab(self) -> None:
        ship_samples(self.order)
        receive_returned(self.order, [self.i2], self.store)
        page = self.post("record_returned")
        self.assertEqual(page.status_code, 200)
        field = page.context["form"].fields["items"]
        self.assertEqual(list(field.queryset), [self.i1])
        self.assertEqual(field.initial, [self.i1.pk])
        response = self.post(
            "record_returned",
            _apply_returned="yes",
            items=[self.i1.pk],
            to_storage=self.store.pk,
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.status_of(self.s1), choices.IN_STORAGE)

    def test_internal_handover_is_skipped(self) -> None:
        Order.objects.filter(pk=self.order.pk).update(
            direction=Order.INTERNAL_HANDOVER, organisation=None
        )
        self.post("ship_samples")
        self.assertFalse(CustodyEvent.objects.exists())

    def test_open_items_column(self) -> None:
        OrderItem.objects.filter(pk=self.i1.pk).update(
            item_status=OrderItem.DONE
        )
        response = self.client.get(self.url)
        order = response.context["cl"].result_list[0]
        self.assertEqual(order.samples, 2)
        self.assertEqual(order.open_items, 1)


class RadiocarbonMatchTest(_Setup):
    """A radiocarbon import matched by the lab's numbers."""

    def setUp(self) -> None:
        super().setUp()
        OrderItem.objects.filter(pk=self.i1.pk).update(external_id="Poz-1")
        OrderItem.objects.filter(pk=self.i2.pk).update(external_id="Poz-2")
        self.client.force_login(self.member)
        self.url = reverse("admin:analysis_radiocarbondating_import")

    def upload(self, content: bytes, order: Order | None = None) -> Any:  # noqa: ANN401  # test client response
        page = self.client.get(self.url)
        self.assertEqual(page.status_code, 200)
        formats = page.context["form"].fields["format"].choices
        value = next(v for v, label in formats if label == "csv")
        data = {
            "format": value,
            "import_file": SimpleUploadedFile("dates.csv", content),
        }
        if order is not None:
            data["order"] = order.pk
        return self.client.post(self.url, data)

    def confirm(self, preview: Any, **override: object) -> Any:  # noqa: ANN401  # test client response
        form = preview.context["confirm_form"]
        self.assertIsNotNone(form)
        return self.client.post(
            reverse("admin:analysis_radiocarbondating_process_import"),
            {**form.initial, **override},
        )

    def status(self, item: OrderItem) -> str:
        return OrderItem.objects.get(pk=item.pk).item_status

    def test_rows_go_to_the_samples_of_their_lab_numbers(self) -> None:
        preview = self.upload(
            b"id,lab_id,age,data_quality\n,Poz-2,1.5,\n, Poz-1 ,2.5,accepted\n",
            self.order,
        )
        self.assertEqual(self.status(self.i1), OrderItem.OPEN)
        self.assertFalse(RadiocarbonDating.objects.exists())
        self.assertEqual(self.confirm(preview).status_code, 302)
        dating = RadiocarbonDating.objects.get(lab_id="Poz-1")
        self.assertEqual(dating.sample, self.s1)
        self.assertEqual(dating.organisation, self.lab)
        self.assertEqual(dating.data_quality, "pending")
        self.assertEqual(
            RadiocarbonDating.objects.get(lab_id="Poz-2").sample, self.s2
        )
        self.assertEqual(self.status(self.i1), OrderItem.DONE)
        self.assertEqual(self.status(self.i2), OrderItem.DONE)

    def test_unknown_lab_number_is_a_row_error(self) -> None:
        preview = self.upload(
            b"id,lab_id,age,age_error\n,Poz-9,1.5,0.1\n", self.order
        )
        self.assertIsNone(preview.context.get("confirm_form"))
        self.assertTrue(preview.context["result"].has_validation_errors())

    def test_lab_in_the_row_is_kept(self) -> None:
        beta = Organisation.objects.create(name="Beta Analytics", kind="lab")
        preview = self.upload(
            b"id,lab,lab_id,age\n,Beta Analytics,Poz-1,1.5\n", self.order
        )
        self.confirm(preview)
        self.assertEqual(RadiocarbonDating.objects.get().organisation, beta)

    def test_any_organisation_of_the_order_is_taken(self) -> None:
        """Before #407 a lab outside a fixed list of names became "Other"."""
        mannheim = Organisation.objects.create(
            name="Mannheim", kind="university"
        )
        Order.objects.filter(pk=self.order.pk).update(organisation=mannheim)
        self.order.refresh_from_db()
        preview = self.upload(b"id,lab_id,age\n,Poz-1,1.5\n", self.order)
        self.confirm(preview)
        self.assertEqual(
            RadiocarbonDating.objects.get().organisation, mannheim
        )

    def test_import_without_order_is_unchanged(self) -> None:
        beta = Organisation.objects.create(name="Beta Analytics", kind="lab")
        preview = self.upload(
            b"id,sample,lab,lab_id,age\n,S1,Beta Analytics,B-1,1.5\n"
        )
        self.assertEqual(self.confirm(preview).status_code, 302)
        dating = RadiocarbonDating.objects.get()
        self.assertEqual(dating.sample, self.s1)
        self.assertEqual(dating.organisation, beta)
        self.assertEqual(self.status(self.i1), OrderItem.OPEN)

    def test_order_the_user_may_not_see_is_refused(self) -> None:
        hidden_sample = Sample.objects.create(
            identifier="H1", project=self.other
        )
        hidden = Order.objects.create(
            reference="2026-081",
            direction=Order.OUTGOING_EXTERNAL,
            organisation=self.lab,
            responsible=Researcher.objects.create(family_name="Else"),
            status=Order.OPEN,
        )
        OrderItem.objects.create(
            order=hidden, sample=hidden_sample, external_id="Poz-1"
        )
        preview = self.upload(b"id,lab_id,age\n,Poz-1,1.5\n", self.order)
        response = self.confirm(preview, order=hidden.pk)
        self.assertEqual(response.status_code, 403)
        self.assertFalse(RadiocarbonDating.objects.exists())
