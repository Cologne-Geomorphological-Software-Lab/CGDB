"""Complete and cancel orders, from the list and the order's page (#414).

Completing an order needs every item done, failed or not measurable
(Order.clean()). Cancelling is possible for drafts and open orders. Both
only set the status: no custody event is recorded.

The buttons on the order's page open a confirmation page; only its POST
changes the status.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django import forms
from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.urls import reverse
from unfold.decorators import action

from .access import can_manage_order
from .models import Order
from .service_admin import OrderActionPages

if TYPE_CHECKING:
    from collections.abc import Iterable

    from django.db.models import QuerySet
    from django.http import HttpRequest, HttpResponse

    from prototype.mixins import AuthenticatedHttpRequest

# The statuses an order may come from, per target status.
_FROM = {
    Order.COMPLETED: frozenset({Order.OPEN}),
    Order.CANCELLED: frozenset({Order.DRAFT, Order.OPEN}),
}


class OrderStatusActionsMixin(OrderActionPages):
    """The actions of OrderAdmin that complete or cancel orders."""

    @admin.action(description="Complete orders", permissions=["change"])
    def complete_orders(
        self, request: AuthenticatedHttpRequest, queryset: QuerySet[Order]
    ) -> None:
        """Complete the selected open orders that have no open item."""
        self._set_status(request, queryset, Order.COMPLETED)

    @admin.action(description="Cancel orders", permissions=["change"])
    def cancel_orders(
        self, request: AuthenticatedHttpRequest, queryset: QuerySet[Order]
    ) -> None:
        """Cancel the selected drafts and open orders."""
        self._set_status(request, queryset, Order.CANCELLED)

    @action(
        description="Complete", url_path="complete", permissions=["complete"]
    )
    def complete_order(
        self, request: AuthenticatedHttpRequest, object_id: str
    ) -> HttpResponse:
        """Confirm, then complete one order."""
        return self._status_page(
            request,
            object_id,
            Order.COMPLETED,
            "Complete order {order}? Every sample must be done, failed or"
            " not measurable.",
        )

    @action(description="Cancel", url_path="cancel", permissions=["cancel"])
    def cancel_order(
        self, request: AuthenticatedHttpRequest, object_id: str
    ) -> HttpResponse:
        """Confirm, then cancel one order."""
        return self._status_page(
            request,
            object_id,
            Order.CANCELLED,
            "Cancel order {order}? Its samples stay where they are; no"
            " custody event is recorded.",
        )

    def has_complete_permission(
        self, request: HttpRequest, object_id: str | None = None
    ) -> bool:
        """Whether the order's page offers "Complete"."""
        return self._may_set(request, object_id, Order.COMPLETED)

    def has_cancel_permission(
        self, request: HttpRequest, object_id: str | None = None
    ) -> bool:
        """Whether the order's page offers "Cancel"."""
        return self._may_set(request, object_id, Order.CANCELLED)

    def _may_set(
        self, request: HttpRequest, object_id: str | None, status: str
    ) -> bool:
        order = (
            Order.objects.filter(pk=object_id).first() if object_id else None
        )
        return (
            order is not None
            and order.status in _FROM[status]
            and can_manage_order(request.user, order)
        )

    def _status_page(
        self,
        request: AuthenticatedHttpRequest,
        object_id: str,
        status: str,
        intro: str,
    ) -> HttpResponse:
        order = get_object_or_404(Order, pk=object_id)
        if request.method == "POST" and "_apply_status" in request.POST:
            self._set_status(request, [order], status)
            return HttpResponseRedirect(
                reverse("admin:logistics_order_change", args=[order.pk])
            )
        return self._form_page(
            request,
            order,
            forms.Form(),
            {
                "title": f"{status.capitalize()} order",
                "intro": intro.format(order=order),
                "action_name": "",
                "apply_name": "_apply_status",
                "submit_label": "Complete"
                if status == Order.COMPLETED
                else "Cancel order",
            },
        )

    def _set_status(
        self,
        request: AuthenticatedHttpRequest,
        orders: Iterable[Order],
        status: str,
    ) -> None:
        """Set *status* on each order the user may manage, or say why not."""
        done = []
        for order in orders:
            if not can_manage_order(request.user, order):
                self.message_user(
                    request,
                    f"You may not manage order {order}; it is unchanged.",
                    messages.WARNING,
                )
                continue
            if order.status not in _FROM[status]:
                self.message_user(
                    request,
                    f"Order {order} is {order.get_status_display().lower()}"  # pyright: ignore[reportAttributeAccessIssue]  # Django-generated choices-field accessor
                    "; it is unchanged.",
                    messages.WARNING,
                )
                continue
            previous = order.status
            order.status = status
            order.updated_by = request.user
            try:
                order.save()
            except ValidationError as exc:
                order.status = previous
                self.message_user(
                    request,
                    f"Order {order}: " + " ".join(exc.messages),
                    messages.ERROR,
                )
                continue
            done.append(str(order))
        if done:
            self.message_user(
                request,
                f"{status.capitalize()}: {', '.join(done)}.",
                messages.SUCCESS,
            )
