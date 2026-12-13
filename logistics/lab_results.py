"""Match imported lab results to the samples of an outgoing order (#365).

An external lab reports results under its own numbers. When the user
picks an open outgoing order on the import page, each row's lab number is
looked up among the order's items (OrderItem.external_id), and the row is
attached to that item's sample. A row whose number is not in the order is
an error. After the confirmed import the matched items are marked done.

Without an order the import works as before.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from django import forms
from django.core.exceptions import PermissionDenied, ValidationError
from import_export.forms import ConfirmImportForm
from unfold.contrib.import_export.forms import ImportForm
from unfold.widgets import UnfoldAdminSelectWidget

from .access import visible_orders
from .models import Order, OrderItem

if TYPE_CHECKING:
    from django.db.models import Model, QuerySet
    from django.http import HttpRequest
    from import_export.fields import Field

    _ResourceBase = Any
    _AdminBase = Any
else:
    _ResourceBase = object
    _AdminBase = object


def matchable_orders(user: object) -> QuerySet[Order]:
    """Open outgoing orders *user* may see."""
    return visible_orders(
        user,
        Order.objects.filter(
            direction=Order.OUTGOING_EXTERNAL, status=Order.OPEN
        ),
    ).distinct()


class OrderMatchImportForm(ImportForm):
    """The import form, with an optional order to match lab numbers in."""

    order = forms.ModelChoiceField(
        queryset=Order.objects.none(),
        required=False,
        widget=UnfoldAdminSelectWidget,
        label="Match lab numbers of order",
        help_text=(
            "Optional. Each row's lab_id is looked up among the lab numbers"
            " of this order and the row goes to that sample; the sample"
            " column is ignored."
        ),
    )

    def __init__(
        self, *args: object, orders: QuerySet[Order], **kwargs: object
    ) -> None:
        """Offer *orders*."""
        super().__init__(*args, **kwargs)
        self.fields["order"].queryset = orders  # pyright: ignore[reportAttributeAccessIssue]  # a ModelChoiceField


class OrderMatchConfirmForm(ConfirmImportForm):
    """The confirm form, carrying the chosen order to the real import."""

    order = forms.CharField(widget=forms.HiddenInput(), required=False)


class OrderMatchImportMixin(_AdminBase):
    """Admin mixin: offer the order on the import page and pass it on."""

    import_form_class = OrderMatchImportForm
    confirm_form_class = OrderMatchConfirmForm

    def get_import_form_kwargs(self, request: HttpRequest) -> dict[str, Any]:
        """Hand the orders the user may match to the form."""
        kwargs: dict[str, Any] = super().get_import_form_kwargs(request)
        kwargs["orders"] = matchable_orders(request.user)
        return kwargs

    def get_confirm_form_initial(
        self, request: HttpRequest, import_form: forms.Form | None
    ) -> dict[str, Any]:
        """Keep the chosen order for the confirm step."""
        initial: dict[str, Any] = super().get_confirm_form_initial(
            request, import_form
        )
        if import_form is not None:
            order = import_form.cleaned_data.get("order")
            initial["order"] = order.pk if order is not None else ""
        return initial

    def get_import_resource_kwargs(
        self, request: HttpRequest, **kwargs: object
    ) -> dict[str, Any]:
        """Pass the chosen order to the resource."""
        resource_kwargs: dict[str, Any] = super().get_import_resource_kwargs(
            request, **kwargs
        )
        cleaned = getattr(kwargs.get("form"), "cleaned_data", None) or {}
        chosen = cleaned.get("order")
        resource_kwargs["order"] = _order_of(request, chosen)
        return resource_kwargs


def _order_of(request: HttpRequest, chosen: object) -> Order | None:
    """The chosen order, looked up again among those the user may match.

    The import form gives an Order, the confirm form its pk as text,
    which could have been changed in the page.
    """
    if chosen in (None, ""):
        return None
    pk = str(chosen.pk if isinstance(chosen, Order) else chosen)
    order = (
        matchable_orders(request.user).filter(pk=int(pk)).first()
        if pk.isdigit()
        else None
    )
    if order is None:
        msg = "This order is not open, or you may not see it."
        raise PermissionDenied(msg)
    return order


class OrderMatchResourceMixin(_ResourceBase):
    """Resource mixin: attach rows to samples by the lab number.

    Expects a "sample" field and the model fields "lab", "lab_id" and
    "data_quality".
    """

    def __init__(self, *, order: Order | None = None, **kwargs: Any) -> None:  # noqa: ANN401  # import-export's keywords
        """Remember the order to match in, if any."""
        super().__init__(**kwargs)
        self.order = order
        self._items: dict[str, list[OrderItem]] | None = None

    def optional_columns(self) -> set[str]:
        """With an order, the sample and lab come from the order's items."""
        columns: set[str] = super().optional_columns()
        if self.order is not None:
            columns |= {"sample", "lab", "data_quality"}
        return columns

    def _items_by_number(self) -> dict[str, list[OrderItem]]:
        """The order's items, by the lab's number."""
        if self._items is None:
            self._items = {}
            items = OrderItem.objects.filter(order=self.order).exclude(
                external_id=""
            )
            for item in items.select_related("sample"):
                self._items.setdefault(item.external_id.strip(), []).append(
                    item
                )
        return self._items

    def _matched_item(self, instance: Model) -> OrderItem | str:
        """The item for the instance's lab number, or why there is none."""
        number = str(getattr(instance, "lab_id", "") or "").strip()
        items = self._items_by_number().get(number, [])
        if len(items) == 1:
            return items[0]
        if items:
            return f"Several samples of order {self.order} have lab number {number}."
        return (
            f"Lab number {number or '(empty)'} is not in order {self.order}."
        )

    def import_field(
        self,
        field: Field,
        instance: Model,
        row: dict[str, Any],
        is_m2m: bool = False,  # noqa: FBT002  # import-export's signature
        **kwargs: Any,  # noqa: ANN401  # import-export's keywords
    ) -> None:
        """Ignore the sample column when matching by lab number."""
        if self.order is not None and field.attribute == "sample":
            return
        super().import_field(field, instance, row, is_m2m, **kwargs)

    def import_instance(
        self,
        instance: Model,
        row: dict[str, Any],
        **kwargs: Any,  # noqa: ANN401  # import-export's keywords
    ) -> None:
        """Set the sample from the order, and the lab if the row has none."""
        errors: dict[str, Any] = {}
        try:
            super().import_instance(instance, row, **kwargs)
        except ValidationError as exc:
            errors = exc.update_error_dict(errors)
        if self.order is not None:
            matched = self._matched_item(instance)
            if isinstance(matched, str):
                errors.setdefault("lab_id", []).append(matched)
            else:
                self._fill_from(instance, matched)
        if errors:
            raise ValidationError(errors)

    def _fill_from(self, instance: Model, item: OrderItem) -> None:
        """Take sample and lab number from *item*; a new result is pending.

        The quality of a result that is already stored is left alone.
        """
        instance.sample = item.sample  # type: ignore[attr-defined]
        instance.lab_id = item.external_id  # type: ignore[attr-defined]
        if not getattr(instance, "lab", ""):
            instance.lab = self._lab_name(instance)  # type: ignore[attr-defined]
        if instance._state.adding:
            instance.data_quality = "pending"  # type: ignore[attr-defined]

    def _lab_name(self, instance: Model) -> str:
        """The order's lab if the model offers it as a choice, else Other."""
        organisation = self.order.organisation if self.order else None
        name = organisation.name if organisation is not None else ""
        lab_field = type(instance)._meta.get_field("lab")
        offered = {
            value
            for value, _label in getattr(lab_field, "choices", None) or []
        }
        return name if name in offered else "Other"

    def after_save_instance(
        self,
        instance: Model,
        row: dict[str, Any],
        **kwargs: Any,  # noqa: ANN401  # import-export's keywords
    ) -> None:
        """Mark the matched item done, unless this is the preview."""
        super().after_save_instance(instance, row, **kwargs)
        if self.order is None or kwargs.get("dry_run"):
            return
        matched = self._matched_item(instance)
        if isinstance(matched, OrderItem) and matched.item_status == (
            OrderItem.OPEN
        ):
            matched.item_status = OrderItem.DONE
            matched.save()
