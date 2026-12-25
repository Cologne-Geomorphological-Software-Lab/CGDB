"""Complete and cancel orders from the list and the order's page (#414)."""

from __future__ import annotations

from typing import Any, ClassVar

from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from guardian.shortcuts import assign_perm

from field_data.models import Sample
from logistics.models import Order, OrderItem
from prototype.models import Organisation, Project, Researcher
from prototype.tests.roles import give_role


class _Setup(TestCase):
    """A member who manages an order of their project's samples."""

    project: ClassVar[Project]
    member: ClassVar[User]
    lab: ClassVar[Organisation]

    @classmethod
    def setUpTestData(cls) -> None:
        cls.project = Project.objects.create(
            title="Status", label="STAT01", status="ACTIVE"
        )
        cls.member = give_role(
            User.objects.create_user(username="status_member", is_staff=True),
            "Researcher",
        )
        for perm in ("view_project", "add_project", "change_project"):
            assign_perm(perm, cls.member, cls.project)
        cls.lab = Organisation.objects.create(name="Lab", kind="lab")

    def order(
        self, status: str = Order.OPEN, item_status: str = OrderItem.OPEN
    ) -> Order:
        order = Order.objects.create(
            reference=f"2026-{Order.objects.count() + 1:03}",
            direction=Order.OUTGOING_EXTERNAL,
            organisation=self.lab,
            responsible=Researcher.objects.create(family_name="Boss"),
        )
        sample = Sample.objects.create(
            identifier=f"S-{order.pk}", project=self.project
        )
        OrderItem.objects.create(
            order=order, sample=sample, item_status=item_status
        )
        # Saved after the items: completing checks them.
        Order.objects.filter(pk=order.pk).update(status=status)
        order.refresh_from_db()
        return order

    def status(self, order: Order) -> str:
        return Order.objects.get(pk=order.pk).status


class ListActionTest(_Setup):
    """"Complete orders" and "Cancel orders" on the order list."""

    def run_action(self, name: str, *orders: Order) -> Any:  # noqa: ANN401  # test client response
        self.client.force_login(self.member)
        return self.client.post(
            reverse("admin:logistics_order_changelist"),
            {
                "action": name,
                ACTION_CHECKBOX_NAME: [order.pk for order in orders],
            },
            follow=True,
        )

    def test_complete_an_order_without_open_items(self) -> None:
        order = self.order(item_status=OrderItem.DONE)
        self.run_action("complete_orders", order)
        self.assertEqual(self.status(order), Order.COMPLETED)

    def test_open_items_keep_the_order_open(self) -> None:
        order = self.order()
        response = self.run_action("complete_orders", order)
        self.assertEqual(self.status(order), Order.OPEN)
        self.assertContains(response, "These items are still open")

    def test_cancel_a_draft(self) -> None:
        order = self.order(status=Order.DRAFT)
        self.run_action("cancel_orders", order)
        self.assertEqual(self.status(order), Order.CANCELLED)

    def test_a_completed_order_is_not_cancelled(self) -> None:
        order = self.order(Order.COMPLETED, OrderItem.DONE)
        response = self.run_action("cancel_orders", order)
        self.assertEqual(self.status(order), Order.COMPLETED)
        self.assertContains(response, "is completed; it is unchanged")

    def test_an_order_the_user_may_not_manage_is_unchanged(self) -> None:
        order = self.order(item_status=OrderItem.DONE)
        foreign = Sample.objects.create(
            identifier="FOREIGN",
            project=Project.objects.create(
                title="Other", label="OTH01", status="ACTIVE"
            ),
        )
        OrderItem.objects.create(
            order=order, sample=foreign, item_status=OrderItem.DONE
        )
        self.run_action("complete_orders", order)
        self.assertEqual(self.status(order), Order.OPEN)


class DetailActionTest(_Setup):
    """The buttons on the order's page confirm before they change it."""

    @staticmethod
    def url(name: str, order: Order) -> str:
        return reverse(f"admin:logistics_order_{name}", args=[order.pk])

    def page(self, order: Order, user: User | None = None) -> Any:  # noqa: ANN401  # test client response
        self.client.force_login(user or self.member)
        return self.client.get(self.url("change", order))

    def test_open_order_offers_both(self) -> None:
        order = self.order()
        response = self.page(order)
        self.assertContains(response, self.url("complete_order", order))
        self.assertContains(response, self.url("cancel_order", order))

    def test_draft_offers_only_cancel(self) -> None:
        order = self.order(status=Order.DRAFT)
        response = self.page(order)
        self.assertNotContains(response, self.url("complete_order", order))
        self.assertContains(response, self.url("cancel_order", order))

    def test_viewer_gets_no_buttons(self) -> None:
        viewer = give_role(
            User.objects.create_user(username="status_viewer", is_staff=True),
            "Viewer",
        )
        assign_perm("view_project", viewer, self.project)
        order = self.order()
        response = self.page(order, viewer)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, self.url("cancel_order", order))
        self.client.force_login(viewer)
        self.assertEqual(
            self.client.get(self.url("cancel_order", order)).status_code, 403
        )

    def test_get_only_asks(self) -> None:
        order = self.order(item_status=OrderItem.DONE)
        self.client.force_login(self.member)
        response = self.client.get(self.url("complete_order", order))
        self.assertContains(response, "Every sample must be done")
        self.assertEqual(self.status(order), Order.OPEN)

    def test_post_completes_and_returns_to_the_order(self) -> None:
        order = self.order(item_status=OrderItem.DONE)
        self.client.force_login(self.member)
        response = self.client.post(
            self.url("complete_order", order), {"_apply_status": "yes"}
        )
        self.assertRedirects(
            response, self.url("change", order), fetch_redirect_response=False
        )
        self.assertEqual(self.status(order), Order.COMPLETED)
