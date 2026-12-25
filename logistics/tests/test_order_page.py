"""The samples tab of an order shows where each sample stands (#414)."""

from __future__ import annotations

from typing import Any, ClassVar

from django.contrib import admin
from django.contrib.auth.models import User
from django.test import RequestFactory, TestCase
from django.urls import reverse
from guardian.shortcuts import assign_perm

from analysis.models import RadiocarbonDating
from field_data.models import Sample
from logistics.choices import IN_STORAGE
from logistics.models import Order, OrderItem, StorageLocation
from logistics.order_admin import OrderItemInline
from prototype.models import Organisation, Project, Researcher
from prototype.tests.roles import give_role


class _Setup(TestCase):
    """An outgoing order with a sample of the member's project and one of
    a project the member cannot see."""

    own: ClassVar[Sample]
    foreign: ClassVar[Sample]
    order: ClassVar[Order]
    member: ClassVar[User]

    @classmethod
    def setUpTestData(cls) -> None:
        mine = Project.objects.create(
            title="Mine", label="MINE01", status="ACTIVE"
        )
        theirs = Project.objects.create(
            title="Theirs", label="THEIRS01", status="ACTIVE"
        )
        cls.member = give_role(
            User.objects.create_user(username="order_viewer", is_staff=True),
            "Researcher",
        )
        for perm in ("view_project", "add_project", "change_project"):
            assign_perm(perm, cls.member, mine)
        cellar = StorageLocation.objects.create(
            code="CR", kind="room", label="Cellar"
        )
        shelf = StorageLocation.objects.create(
            code="SH", kind="shelf", label="Shelf", parent=cellar
        )
        vault = StorageLocation.objects.create(
            code="VT", kind="room", label="Vault"
        )
        cls.own = Sample.objects.create(
            identifier="OWN-1", project=mine, preparation_state="prepared"
        )
        cls.foreign = Sample.objects.create(
            identifier="FOREIGN-1", project=theirs
        )
        Sample.objects.filter(pk=cls.own.pk).update(
            current_storage=shelf, custody_status=IN_STORAGE
        )
        Sample.objects.filter(pk=cls.foreign.pk).update(
            current_storage=vault, custody_status=IN_STORAGE
        )
        cls.order = Order.objects.create(
            reference="2026-414",
            direction=Order.OUTGOING_EXTERNAL,
            organisation=Organisation.objects.create(name="Lab", kind="lab"),
            responsible=Researcher.objects.create(family_name="Boss"),
        )
        for sample in (cls.own, cls.foreign):
            OrderItem.objects.create(order=cls.order, sample=sample)

    def page(self, user: User) -> Any:  # noqa: ANN401  # test client response
        self.client.force_login(user)
        response = self.client.get(
            reverse("admin:logistics_order_change", args=[self.order.pk])
        )
        self.assertEqual(response.status_code, 200)
        return response


class SampleDetailsTest(_Setup):
    """Project, preparation, custody and storage of each sample."""

    def test_details_of_a_visible_sample(self) -> None:
        response = self.page(self.member)
        self.assertContains(response, "MINE01")
        self.assertContains(response, "Prepared")
        self.assertContains(response, "In storage")
        self.assertContains(response, "Cellar › Shelf")

    def test_details_of_a_foreign_sample_stay_hidden(self) -> None:
        response = self.page(self.member)
        self.assertContains(response, "FOREIGN-1")
        self.assertNotContains(response, "THEIRS01")
        self.assertNotContains(response, "Vault")

    def test_superuser_sees_all(self) -> None:
        response = self.page(User.objects.create_superuser(username="root"))
        self.assertContains(response, "THEIRS01")
        self.assertContains(response, "Vault")


class QueryCountTest(_Setup):
    """The details come with the items, without a query per sample."""

    def test_columns_need_no_further_queries(self) -> None:
        request = RequestFactory().get("/")
        request.user = self.member
        inline = OrderItemInline(Order, admin.site)
        items = list(inline.get_queryset(request).filter(order=self.order))
        with self.assertNumQueries(0):
            cells = [
                (
                    inline.project(item),
                    inline.preparation_state(item),
                    inline.custody_status(item),
                    inline.storage(item),
                )
                for item in items
            ]
        self.assertIn(("MINE01", "Prepared", "In storage", "Cellar › Shelf"), cells)
        self.assertIn(("—", "—", "—", "—"), cells)


class AnalysesTest(_Setup):
    """Analysis labels and the links to add a measurement (#414)."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        for sample in (cls.own, cls.foreign):
            RadiocarbonDating.objects.create(sample=sample, lab_id="C-1")

    @staticmethod
    def tab(sample: Sample) -> str:
        return reverse(
            "admin:field_data_sample_radiocarbondating", args=[sample.pk]
        )

    @staticmethod
    def add(sample: Sample) -> str:
        return reverse(
            "admin:field_data_sample_grainsize_add", args=[sample.pk]
        )

    def test_labels_link_to_the_samples_tabs(self) -> None:
        response = self.page(self.member)
        self.assertContains(response, self.tab(self.own))
        self.assertNotContains(response, self.tab(self.foreign))

    def test_member_may_add_to_own_samples_only(self) -> None:
        response = self.page(self.member)
        self.assertContains(response, self.add(self.own))
        self.assertNotContains(response, self.add(self.foreign))

    def test_viewer_gets_no_add_links(self) -> None:
        viewer = give_role(
            User.objects.create_user(username="order_reader", is_staff=True),
            "Viewer",
        )
        assign_perm("view_project", viewer, self.own.project)
        response = self.page(viewer)
        self.assertContains(response, self.tab(self.own))
        self.assertNotContains(response, self.add(self.own))

    def test_add_link_opens_the_form(self) -> None:
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(self.add(self.own)).status_code, 200)

    def test_columns_need_no_further_queries(self) -> None:
        request = RequestFactory().get("/")
        request.user = self.member
        inline = OrderItemInline(Order, admin.site)
        inline.get_formset(request, self.order)
        items = list(inline.get_queryset(request).filter(order=self.order))
        with self.assertNumQueries(0):
            cells = [
                (inline.analyses(item), inline.add_measurement(item))
                for item in items
            ]
        hidden = [cell for cell in cells if cell == ("—", "—")]
        self.assertEqual(len(hidden), 1)
