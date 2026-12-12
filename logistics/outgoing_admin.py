"""Order actions for outgoing orders to an external lab (#365).

"Ship samples" records that the samples left for the lab. "Set lab
numbers…" stores the numbers the lab gave them, from a pasted list.
"Record returned material…" records what the lab sent back. All three need
an outgoing order the user may manage.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from django import forms
from django.contrib import admin, messages
from unfold.widgets import (
    UnfoldAdminCheckboxSelectMultipleWidget,
    UnfoldAdminSelectWidget,
    UnfoldAdminTextareaWidget,
)

from . import choices, outgoing
from .access import can_manage_order
from .models import Order, OrderItem, StorageLocation
from .service_admin import OrderActionPages, researcher_of

if TYPE_CHECKING:
    from django.db.models import QuerySet
    from django.http import HttpResponse

    from prototype.mixins import AuthenticatedHttpRequest


class LabNumbersForm(forms.Form):
    """A pasted list of sample identifiers and the lab's numbers."""

    numbers = forms.CharField(
        widget=UnfoldAdminTextareaWidget,
        label="Lab numbers",
        help_text=(
            "One sample per line: the sample identifier, then the lab's"
            " number, separated by a tab, a semicolon or a comma. Two"
            " columns copied from a spreadsheet work as they are."
        ),
    )


class _ItemChoiceField(forms.ModelMultipleChoiceField):  # type: ignore[type-arg]  # generic only in the stubs
    """Order items, labelled by their sample and the lab's number."""

    def label_from_instance(self, obj: Any) -> str:  # noqa: ANN401  # Django passes a model instance
        """Return e.g. "S-12 (Poz-12345)"."""
        item: OrderItem = obj
        if item.external_id:
            return f"{item.sample} ({item.external_id})"
        return str(item.sample)


class ReturnedForm(forms.Form):
    """Which samples came back, and where they are stored now."""

    items = _ItemChoiceField(
        queryset=OrderItem.objects.none(),
        widget=UnfoldAdminCheckboxSelectMultipleWidget,
        label="Samples",
        help_text="Samples of the order that are at the lab now.",
    )
    to_storage = forms.ModelChoiceField(
        queryset=StorageLocation.objects.all(),
        widget=UnfoldAdminSelectWidget,
        label="Store in",
    )

    def __init__(self, *args: object, order: Order, **kwargs: object) -> None:
        """Offer the items of *order* whose samples are at the lab."""
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        at_lab = OrderItem.objects.filter(
            order=order, sample__custody_status=choices.AT_EXTERNAL
        ).select_related("sample")
        field = self.fields["items"]
        field.queryset = at_lab  # type: ignore[attr-defined]
        field.initial = [item.pk for item in at_lab]


class OutgoingOrderActionsMixin(OrderActionPages):
    """The actions of OrderAdmin for outgoing orders."""

    def _outgoing_orders(
        self, request: AuthenticatedHttpRequest, queryset: QuerySet[Order]
    ) -> list[Order]:
        """Return the selected outgoing orders the user may manage."""
        orders = [
            order
            for order in queryset.select_related("organisation")
            if order.direction == Order.OUTGOING_EXTERNAL
            and can_manage_order(request.user, order)
        ]
        if len(orders) < queryset.count():
            self.message_user(
                request,
                "Skipped orders that are no outgoing orders or that you may"
                " not manage.",
                messages.WARNING,
            )
        return orders

    def _single_outgoing_order(
        self, request: AuthenticatedHttpRequest, queryset: QuerySet[Order]
    ) -> Order | None:
        """Return the one selected outgoing order, or None with a message."""
        if queryset.count() != 1:
            self.message_user(
                request, "Select exactly one order.", messages.WARNING
            )
            return None
        orders = self._outgoing_orders(request, queryset)
        return orders[0] if orders else None

    @admin.action(description="Ship samples", permissions=["change"])
    def ship_samples(
        self, request: AuthenticatedHttpRequest, queryset: QuerySet[Order]
    ) -> None:
        """Record that the samples of the selected open orders left."""
        for order in self._outgoing_orders(request, queryset):
            if order.status != Order.OPEN:
                self.message_user(
                    request,
                    f"Order {order} is not open; open it before shipping.",
                    messages.WARNING,
                )
                continue
            result = outgoing.ship_samples(order, by=researcher_of(request))
            self.message_user(
                request,
                f"{result.shipped} sample(s) of order {order} shipped to"
                f" {order.organisation}.",
                messages.SUCCESS,
            )
            if result.skipped:
                self.message_user(
                    request,
                    "Already out, returned or gone, skipped: "
                    + ", ".join(result.skipped),
                    messages.WARNING,
                )

    @admin.action(description="Set lab numbers…", permissions=["change"])
    def set_lab_numbers(
        self, request: AuthenticatedHttpRequest, queryset: QuerySet[Order]
    ) -> HttpResponse | None:
        """Store the lab's numbers for the samples of one order."""
        order = self._single_outgoing_order(request, queryset)
        if order is None:
            return None
        if "_apply_numbers" in request.POST:
            form = LabNumbersForm(request.POST)
            if form.is_valid():
                self._report_numbers(
                    request,
                    order,
                    outgoing.set_lab_numbers(
                        order, form.cleaned_data["numbers"]
                    ),
                )
                return None
        else:
            form = LabNumbersForm()
        return self._form_page(
            request,
            order,
            form,
            {
                "title": "Set lab numbers",
                "intro": (
                    f"Store the numbers {order.organisation} gave the"
                    f" samples of order {order}."
                ),
                "action_name": "set_lab_numbers",
                "apply_name": "_apply_numbers",
                "submit_label": "Save",
            },
        )

    def _report_numbers(
        self,
        request: AuthenticatedHttpRequest,
        order: Order,
        result: outgoing.LabNumbers,
    ) -> None:
        """Tell the user what was stored and which lines were not."""
        self.message_user(
            request,
            f"{result.updated} lab number(s) stored for order {order}.",
            messages.SUCCESS,
        )
        problems = [
            (result.unknown, "Not in this order"),
            (result.ambiguous, "Several samples of the order share"),
            (result.malformed, "No second column"),
        ]
        for lines, text in problems:
            if lines:
                self.message_user(
                    request,
                    f"{text}, skipped: " + ", ".join(lines),
                    messages.WARNING,
                )

    @admin.action(
        description="Record returned material…", permissions=["change"]
    )
    def record_returned(
        self, request: AuthenticatedHttpRequest, queryset: QuerySet[Order]
    ) -> HttpResponse | None:
        """Record which samples of one order came back from the lab."""
        order = self._single_outgoing_order(request, queryset)
        if order is None:
            return None
        if "_apply_returned" in request.POST:
            form = ReturnedForm(request.POST, order=order)
            if form.is_valid():
                count = outgoing.receive_returned(
                    order,
                    form.cleaned_data["items"],
                    form.cleaned_data["to_storage"],
                    by=researcher_of(request),
                )
                self.message_user(
                    request,
                    f"{count} sample(s) of order {order} back from"
                    f" {order.organisation}.",
                    messages.SUCCESS,
                )
                return None
        else:
            form = ReturnedForm(order=order)
        return self._form_page(
            request,
            order,
            form,
            {
                "title": "Record returned material",
                "intro": (
                    f"Record which samples of order {order} came back from"
                    f" {order.organisation}."
                ),
                "action_name": "record_returned",
                "apply_name": "_apply_returned",
                "submit_label": "Record",
            },
        )
