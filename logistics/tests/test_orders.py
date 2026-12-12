"""Tests for orders (#362).

Covers the rules per direction, the one-open-outgoing-order rule, the link
from custody events to order items, who sees and manages an order, the
order admin with its items, and the "Add to order…" action.
"""

from __future__ import annotations

from typing import ClassVar

from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from guardian.shortcuts import assign_perm

from field_data.models import Sample
from logistics.access import can_manage_order, visible_orders
from logistics.models import CustodyEvent, Order, OrderItem
from logistics.services import record_custody_event
from prototype.models import Organisation, Project, Researcher, ResearchGroup
from prototype.tests.roles import give_role


def _member(username: str, project: Project, role: str = "Researcher") -> User:
    user = give_role(
        User.objects.create_user(username=username, is_staff=True), role
    )
    for perm in ("view_project", "add_project", "change_project"):
        assign_perm(perm, user, project)
    return user


class _Setup(TestCase):
    """Two projects, a lab, a responsible researcher and some samples."""

    project: ClassVar[Project]
    other: ClassVar[Project]
    lab: ClassVar[Organisation]
    boss: ClassVar[Researcher]
    member: ClassVar[User]

    @classmethod
    def setUpTestData(cls) -> None:
        cls.project = Project.objects.create(
            title="Main", label="MAIN", status="ACTIVE"
        )
        cls.other = Project.objects.create(
            title="Other", label="OTH", status="ACTIVE"
        )
        cls.lab = Organisation.objects.create(name="Dating lab", kind="lab")
        cls.member = _member("ord_member", cls.project)
        cls.boss = Researcher.objects.create(
            family_name="Boss", user=cls.member
        )

    def sample(self, identifier: str, project: Project | None = None) -> Sample:
        return Sample.objects.create(
            identifier=identifier, project=project or self.project
        )

    def order(self, reference: str, **fields: object) -> Order:
        fields.setdefault("direction", Order.OUTGOING_EXTERNAL)
        if fields["direction"] == Order.OUTGOING_EXTERNAL:
            fields.setdefault("organisation", self.lab)
        return Order.objects.create(
            reference=reference, responsible=self.boss, **fields
        )


class DirectionRulesTest(_Setup):
    """Each direction uses its own fields."""

    def test_internal_handover_has_no_organisation(self) -> None:
        with self.assertRaises(ValidationError) as ctx:
            self.order(
                "I-1",
                direction=Order.INTERNAL_HANDOVER,
                organisation=self.lab,
            )
        self.assertIn("organisation", ctx.exception.message_dict)

    def test_outgoing_order_names_the_lab(self) -> None:
        with self.assertRaises(ValidationError) as ctx:
            self.order("O-1", organisation=None)
        self.assertIn("organisation", ctx.exception.message_dict)

    def test_service_order_needs_lab_and_client(self) -> None:
        with self.assertRaises(ValidationError) as ctx:
            self.order("S-1", direction=Order.INCOMING_SERVICE)
        self.assertIn("lab", ctx.exception.message_dict)
        self.assertIn("requested_by", ctx.exception.message_dict)

    def test_client_only_on_service_orders(self) -> None:
        with self.assertRaises(ValidationError) as ctx:
            self.order(
                "I-2",
                direction=Order.INTERNAL_HANDOVER,
                requested_by=self.boss,
            )
        self.assertIn("requested_by", ctx.exception.message_dict)


class OpenOutgoingTest(_Setup):
    """A sample is in at most one open outgoing order."""

    def test_second_open_outgoing_order_is_refused(self) -> None:
        sample = self.sample("S1")
        first = self.order("O-1", status=Order.OPEN)
        OrderItem.objects.create(order=first, sample=sample)
        second = self.order("O-2", status=Order.OPEN)
        with self.assertRaises(ValidationError) as ctx:
            OrderItem.objects.create(order=second, sample=sample)
        self.assertIn("sample", ctx.exception.message_dict)

    def test_opening_a_draft_with_a_busy_sample_is_refused(self) -> None:
        sample = self.sample("S1")
        OrderItem.objects.create(
            order=self.order("O-1", status=Order.OPEN), sample=sample
        )
        draft = self.order("O-2")
        OrderItem.objects.create(order=draft, sample=sample)
        draft.status = Order.OPEN
        with self.assertRaises(ValidationError) as ctx:
            draft.save()
        self.assertIn("status", ctx.exception.message_dict)

    def test_internal_handover_does_not_count(self) -> None:
        sample = self.sample("S1")
        OrderItem.objects.create(
            order=self.order("O-1", status=Order.OPEN), sample=sample
        )
        handover = self.order(
            "I-1", direction=Order.INTERNAL_HANDOVER, status=Order.OPEN
        )
        OrderItem.objects.create(order=handover, sample=sample)

    def test_sample_once_per_order(self) -> None:
        sample = self.sample("S1")
        order = self.order("O-1")
        OrderItem.objects.create(order=order, sample=sample)
        with self.assertRaises(ValidationError):
            OrderItem.objects.create(order=order, sample=sample)


class CustodyLinkTest(_Setup):
    """A custody event can name the order item it belongs to."""

    def test_event_for_the_items_sample(self) -> None:
        sample = self.sample("S1")
        item = OrderItem.objects.create(
            order=self.order("O-1", status=Order.OPEN), sample=sample
        )
        event = record_custody_event(
            sample=sample,
            kind=CustodyEvent.SHIPPED,
            organisation=self.lab,
            order_item=item,
        )
        self.assertEqual(event.order_item, item)

    def test_event_for_another_sample_is_refused(self) -> None:
        item = OrderItem.objects.create(
            order=self.order("O-1"), sample=self.sample("S1")
        )
        with self.assertRaises(ValidationError) as ctx:
            record_custody_event(
                sample=self.sample("S2"),
                kind=CustodyEvent.SHIPPED,
                organisation=self.lab,
                order_item=item,
            )
        self.assertIn("order_item", ctx.exception.message_dict)


class AccessTest(_Setup):
    """Who sees and who manages an order."""

    def test_member_manages_an_order_of_their_samples(self) -> None:
        order = self.order("O-1")
        OrderItem.objects.create(order=order, sample=self.sample("S1"))
        self.assertTrue(can_manage_order(self.member, order))

    def test_samples_of_a_foreign_project_block_managing(self) -> None:
        order = self.order("O-1")
        OrderItem.objects.create(order=order, sample=self.sample("S1"))
        OrderItem.objects.create(
            order=order, sample=self.sample("F1", self.other)
        )
        self.assertFalse(can_manage_order(self.member, order))

    def test_service_order_is_managed_by_its_pis(self) -> None:
        order = self.order(
            "S-1",
            direction=Order.INCOMING_SERVICE,
            project=self.project,
            lab=ResearchGroup.objects.create(
                label="Geochronology", head_of_group=self.boss
            ),
            requested_by=Researcher.objects.create(
                family_name="Client", position="EX", organisation=self.lab
            ),
        )
        pi = _member("ord_pi", self.project, "Principal Investigator")
        self.assertTrue(can_manage_order(pi, order))
        self.assertFalse(can_manage_order(self.member, order))

    def test_visibility(self) -> None:
        order = self.order("O-1")
        OrderItem.objects.create(order=order, sample=self.sample("S1"))
        outsider = _member("ord_out", self.other)
        assistant = User.objects.create_user(username="ord_assistant")
        order.assignees.add(
            Researcher.objects.create(family_name="Help", user=assistant)
        )
        for user, visible in (
            (self.member, True),
            (outsider, False),
            (assistant, True),
        ):
            with self.subTest(user=user.username):
                self.assertEqual(
                    visible_orders(user, Order.objects.all()).exists(),
                    visible,
                )


class OrderAdminTest(_Setup):
    """The order page with its items, and the sample action."""

    def form_data(self, sample: Sample, **fields: object) -> dict[str, object]:
        return {
            "reference": "2026-001",
            "direction": Order.OUTGOING_EXTERNAL,
            "status": Order.DRAFT,
            "responsible": self.boss.pk,
            "organisation": self.lab.pk,
            "items-TOTAL_FORMS": "1",
            "items-INITIAL_FORMS": "0",
            "items-0-sample": sample.pk,
            "items-0-item_status": OrderItem.OPEN,
            **fields,
        }

    def test_member_creates_an_order_with_samples(self) -> None:
        sample = self.sample("S1")
        self.client.force_login(self.member)
        response = self.client.post(
            reverse("admin:logistics_order_add"), self.form_data(sample)
        )
        self.assertEqual(response.status_code, 302)
        order = Order.objects.get(reference="2026-001")
        self.assertEqual(
            list(order.items.values_list("sample", flat=True)),  # pyright: ignore[reportAttributeAccessIssue]  # reverse FK related_name accessor
            [sample.pk],
        )
        self.assertEqual(order.created_by, self.member)

    def test_foreign_sample_is_refused(self) -> None:
        foreign = self.sample("F1", self.other)
        self.client.force_login(self.member)
        response = self.client.post(
            reverse("admin:logistics_order_add"), self.form_data(foreign)
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Order.objects.exists())

    def test_order_list_shows_visible_orders_only(self) -> None:
        mine = self.order("O-1")
        OrderItem.objects.create(order=mine, sample=self.sample("S1"))
        theirs = self.order("O-2")
        OrderItem.objects.create(
            order=theirs, sample=self.sample("F1", self.other)
        )
        self.client.force_login(_member("ord_viewer", self.project))
        response = self.client.get(reverse("admin:logistics_order_changelist"))
        self.assertEqual(list(response.context["cl"].result_list), [mine])

    def test_add_to_order_action(self) -> None:
        busy = self.sample("B1")
        OrderItem.objects.create(
            order=self.order("O-0", status=Order.OPEN), sample=busy
        )
        free = self.sample("F1")
        target = self.order("O-1", status=Order.OPEN)
        self.client.force_login(self.member)
        self.client.post(
            reverse("admin:field_data_sample_changelist"),
            {
                "action": "add_to_order",
                ACTION_CHECKBOX_NAME: [busy.pk, free.pk],
                "_apply_order": "yes",
                "order": target.pk,
            },
        )
        self.assertEqual(
            list(target.items.values_list("sample", flat=True)),  # pyright: ignore[reportAttributeAccessIssue]  # reverse FK related_name accessor
            [free.pk],
        )
