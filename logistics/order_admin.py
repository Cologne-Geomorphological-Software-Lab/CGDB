"""Admin for orders (#362).

OrderAdmin lists the orders a user may see and lets those who may manage
an order change it and its items (logistics.access). AddToOrderMixin gives
the sample changelist the action "Add to order…", so an order can be
filled from a filtered selection.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar, cast

from django import forms
from django.apps import apps
from django.contrib import admin, messages
from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
from django.core.exceptions import ValidationError
from django.db.models import Count, Exists, OuterRef, Q
from django.forms.models import BaseInlineFormSet
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils.html import format_html, format_html_join
from unfold.admin import ModelAdmin, TabularInline
from unfold.contrib.filters.admin import (
    ChoicesDropdownFilter,
    RelatedDropdownFilter,
)
from unfold.decorators import display
from unfold.widgets import UnfoldAdminSelectWidget

from field_data.analyses import (
    ANALYSIS_TYPES,
    AnalysisType,
    analyses_of,
    analysis_labels,
    annotate_analyses,
)
from prototype.access import (
    accessible_samples,
    has_model_perm,
    is_principal_investigator_of,
    is_superuser,
)
from prototype.mixins import AUDIT_READONLY_FIELDS, HideAuditFieldsOnAddMixin
from prototype.models import Project, Researcher

from .access import (
    can_manage_order,
    may_add_sample,
    sample_project,
    visible_orders,
)
from .custody_admin import STORAGE_PATH
from .models import Order, OrderItem, samples_in_other_open_outgoing_orders
from .outgoing_admin import OutgoingOrderActionsMixin
from .service_admin import ServiceOrderActionsMixin
from .status_admin import OrderStatusActionsMixin

if TYPE_CHECKING:
    from django.contrib.admin import AdminSite
    from django.db.models import ForeignKey, Model, QuerySet
    from django.forms import ModelChoiceField
    from django.http import HttpRequest, HttpResponse
    from django.utils.safestring import SafeString

    from field_data.models import Sample
    from prototype.mixins import AuthenticatedHttpRequest


class OrderItemFormSet(BaseInlineFormSet):  # type: ignore[type-arg]  # generic only in the stubs
    """Checks the samples of an order against the user and other orders.

    OrderAdmin.get_formset() sets `request` on the generated class.
    """

    request: ClassVar[HttpRequest]

    def clean(self) -> None:
        """Refuse samples the user may not add, and doubly sent samples."""
        super().clean()
        order: Order = self.instance
        kept = self._kept_forms()
        refused = [
            form.cleaned_data["sample"]
            for form in kept
            if "sample" in form.changed_data
            and not may_add_sample(
                self.request.user, order, form.cleaned_data["sample"]
            )
        ]
        if refused:
            raise ValidationError(
                "You may not add these samples to this order: "
                + ", ".join(str(s) for s in refused)
                + "."
            )
        if not order.is_open_outgoing:
            return
        busy = samples_in_other_open_outgoing_orders(
            [form.cleaned_data["sample"].pk for form in kept],
            exclude_order=order,
        )
        if busy:
            raise ValidationError(
                "Already in another open outgoing order: "
                + ", ".join(busy)
                + "."
            )

    def _kept_forms(self) -> list[Any]:
        """Forms that will hold a sample after saving."""
        return [
            form
            for form in self.forms
            if form.cleaned_data
            and not form.cleaned_data.get("DELETE")
            and form.cleaned_data.get("sample") is not None
        ]


# Shown in place of the details of a sample the user may not view.
_HIDDEN = "—"


class OrderItemInline(TabularInline):
    """The samples of an order, with where each stands (#414).

    An order can hold samples of projects the user cannot see; their
    details stay hidden, only the identifier shows as before.
    """

    model = OrderItem
    formset = OrderItemFormSet
    extra = 0
    tab = True
    autocomplete_fields = ["sample"]
    fields = [
        "sample",
        "project",
        "preparation_state",
        "custody_status",
        "storage",
        "analyses",
        "add_measurement",
        "external_id",
        "item_status",
        "note",
    ]
    readonly_fields = [
        "project",
        "preparation_state",
        "custody_status",
        "storage",
        "analyses",
        "add_measurement",
    ]
    verbose_name = "sample"
    verbose_name_plural = "samples"

    def __init__(
        self, parent_model: type[Model], admin_site: AdminSite
    ) -> None:
        """Start without analyses; get_formset() looks them up per page."""
        super().__init__(parent_model, admin_site)
        self._analyses: dict[int, list[tuple[AnalysisType, bool]]] = {}
        self._addable: dict[str, set[int]] = {}

    def get_queryset(self, request: HttpRequest) -> QuerySet[OrderItem]:
        """Items with their samples, and whether the user may view each."""
        visible = accessible_samples(request.user).filter(
            pk=OuterRef("sample_id")
        )
        items: QuerySet[OrderItem] = super().get_queryset(request)
        return items.select_related(
            "sample__project",
            "sample__location__project",
            f"sample__{STORAGE_PATH}",
        ).annotate(sample_visible=Exists(visible))

    @staticmethod
    def _visible_sample(item: OrderItem) -> Sample | None:
        """The item's sample if the user may view it."""
        if item.pk is None or not getattr(item, "sample_visible", False):
            return None
        return item.sample

    @display(description="Project")
    def project(self, item: OrderItem) -> str:
        """The sample's project, directly or through its location."""
        sample = self._visible_sample(item)
        project = sample_project(sample) if sample is not None else None
        return _HIDDEN if project is None else str(project)

    @display(description="Preparation")
    def preparation_state(self, item: OrderItem) -> str:
        """What was done to the material."""
        sample = self._visible_sample(item)
        if sample is None:
            return _HIDDEN
        return sample.get_preparation_state_display()  # pyright: ignore[reportAttributeAccessIssue]  # Django-generated choices-field accessor

    @display(description="Custody")
    def custody_status(self, item: OrderItem) -> str:
        """The custody status after the sample's latest event."""
        sample = self._visible_sample(item)
        if sample is None:
            return _HIDDEN
        return sample.get_custody_status_display()  # pyright: ignore[reportAttributeAccessIssue]  # Django-generated choices-field accessor

    @display(description="Storage")
    def storage(self, item: OrderItem) -> str:
        """Where the sample is now, as its path."""
        sample = self._visible_sample(item)
        if sample is None or sample.current_storage is None:
            return _HIDDEN
        return str(sample.current_storage)

    def get_formset(
        self,
        request: HttpRequest,
        obj: Order | None = None,
        **kwargs: object,
    ) -> type[OrderItemFormSet]:
        """Hand the request to the formset's checks; look up analyses.

        The analyses of the order's samples, and to which of them the user
        may add a record of each type, come in a fixed number of queries.
        """
        # get_formset() builds a subclass of self.formset, OrderItemFormSet.
        formset = cast(
            "type[OrderItemFormSet]",
            super().get_formset(request, obj, **kwargs),
        )
        formset.request = request
        if obj is not None and obj.pk is not None:
            self._look_up_analyses(request, obj)
        return formset

    def _look_up_analyses(self, request: HttpRequest, order: Order) -> None:
        samples = accessible_samples(request.user).filter(
            order_items__order=order
        )
        self._analyses = {
            sample.pk: analyses_of(sample)
            for sample in annotate_analyses(samples)
        }
        for analysis in ANALYSIS_TYPES:
            model_admin = cast(
                "Any", admin.site._registry[apps.get_model(analysis.model)]
            )
            self._addable[analysis.key] = model_admin.samples_open_for_adding(
                request, self._analyses
            )

    @display(description="Analyses")
    def analyses(self, item: OrderItem) -> SafeString | str:
        """One label per analysis type the sample has, linking to its tab."""
        sample = self._visible_sample(item)
        if sample is None:
            return _HIDDEN
        return analysis_labels(sample.pk, self._analyses.get(sample.pk, []))

    @display(description="Add measurement")
    def add_measurement(self, item: OrderItem) -> SafeString | str:
        """Links to add a record of each type the user may add here."""
        sample = self._visible_sample(item)
        if sample is None:
            return _HIDDEN
        links = [
            (
                reverse(
                    "admin:field_data_sample_"
                    f"{apps.get_model(analysis.model)._meta.model_name}_add",
                    args=[sample.pk],
                ),
                analysis.name,
            )
            for analysis in ANALYSIS_TYPES
            if sample.pk in self._addable.get(analysis.key, set())
        ]
        if not links:
            return _HIDDEN
        return format_html(
            '<details><summary class="cursor-pointer whitespace-nowrap">'
            "Add…</summary><ul>{}</ul></details>",
            format_html_join(
                "",
                '<li><a href="{}" class="underline whitespace-nowrap">{}</a></li>',
                links,
            ),
        )

    def has_add_permission(
        self, request: HttpRequest, obj: Order | None = None
    ) -> bool:
        """Follow the order: whoever may manage it edits its items."""
        return _may_edit(request, obj)

    def has_change_permission(
        self, request: HttpRequest, obj: Order | None = None
    ) -> bool:
        """Follow the order."""
        return _may_edit(request, obj)

    def has_delete_permission(
        self, request: HttpRequest, obj: Order | None = None
    ) -> bool:
        """Follow the order."""
        return _may_edit(request, obj)


def _may_edit(request: HttpRequest, order: Order | None) -> bool:
    """Whether the user may edit *order*, or create one when it is None."""
    if order is None:
        return has_model_perm(request.user, "add", Order)
    return can_manage_order(request.user, order)


class OrderAdmin(
    HideAuditFieldsOnAddMixin,
    OutgoingOrderActionsMixin,
    ServiceOrderActionsMixin,
    OrderStatusActionsMixin,
    ModelAdmin,
):
    """Orders the user may see; editable by those who may manage them."""

    change_form_show_cancel_button = True
    list_fullwidth = True
    list_display = [
        "reference",
        "direction",
        "status",
        "responsible",
        "organisation",
        "due_date",
        "sample_count",
        "open_item_count",
    ]
    list_filter = [
        ("direction", ChoicesDropdownFilter),
        ("status", ChoicesDropdownFilter),
        ("responsible", RelatedDropdownFilter),
        ("assignees", RelatedDropdownFilter),
        ("requested_by", RelatedDropdownFilter),
        ("lab", RelatedDropdownFilter),
    ]
    list_filter_sheet = False
    list_filter_submit = True
    search_fields = ["reference", "billing_reference", "items__external_id"]
    autocomplete_fields = [
        "responsible",
        "assignees",
        "organisation",
        "project",
    ]
    readonly_fields = AUDIT_READONLY_FIELDS
    inlines = [OrderItemInline]
    actions = [
        "ship_samples",
        "set_lab_numbers",
        "record_returned",
        "receive_samples",
        "return_to_client",
        "export_for_client",
        "complete_orders",
        "cancel_orders",
    ]
    actions_detail = ["complete_order", "cancel_order"]
    fieldsets = (
        (
            None,
            {
                "fields": (
                    ("reference", "direction"),
                    ("status", "due_date"),
                    ("responsible", "assignees"),
                    "requested_analysis",
                    ("organisation", "requested_by"),
                    ("lab", "project"),
                    "billing_reference",
                    "note",
                    ("created_by", "created_at"),
                    ("updated_by", "modified_at"),
                ),
            },
        ),
    )

    def get_queryset(self, request: HttpRequest) -> QuerySet[Order]:
        """Visible orders, with the number of samples and of open ones."""
        queryset: QuerySet[Order] = visible_orders(
            request.user,
            super()
            .get_queryset(request)
            .select_related("responsible", "organisation"),
        ).annotate(
            samples=Count("items"),
            open_items=Count(
                "items", filter=Q(items__item_status=OrderItem.OPEN)
            ),
        )
        return queryset

    @display(description="Samples", ordering="samples")
    def sample_count(self, obj: Order) -> int:
        """Number of samples in the order."""
        return getattr(obj, "samples", 0)

    @display(description="Open items", ordering="open_items")
    def open_item_count(self, obj: Order) -> int:
        """Number of items not yet done, failed or not measurable."""
        return getattr(obj, "open_items", 0)

    def formfield_for_foreignkey(
        self,
        db_field: ForeignKey[Any, Any],
        request: HttpRequest,
        **kwargs: object,
    ) -> ModelChoiceField[Any] | None:
        """Offer service projects the user leads, and external clients only.

        An empty project creates a new service project on save (#364).
        """
        if db_field.name == "project":
            service = Project.objects.filter(kind=Project.SERVICE)
            if not is_superuser(request.user):
                led = [
                    project.pk
                    for project in service
                    if is_principal_investigator_of(request.user, project)
                ]
                service = service.filter(pk__in=led)
            kwargs["queryset"] = service
        elif db_field.name == "requested_by":
            kwargs["queryset"] = Researcher.objects.filter(
                position="EX"
            ).select_related("organisation")
        field: ModelChoiceField[Any] | None = super().formfield_for_foreignkey(
            db_field, request, **kwargs
        )
        return field

    def has_view_permission(
        self, request: HttpRequest, obj: Order | None = None
    ) -> bool:
        """Model permission, and the order among the visible ones."""
        if not super().has_view_permission(request, obj):
            return False
        return (
            obj is None
            or (
                visible_orders(request.user, Order.objects.filter(pk=obj.pk))
            ).exists()
        )

    def has_change_permission(
        self, request: HttpRequest, obj: Order | None = None
    ) -> bool:
        """Model permission, and may manage the order."""
        if not super().has_change_permission(request, obj):
            return False
        return obj is None or can_manage_order(request.user, obj)

    def has_delete_permission(
        self, request: HttpRequest, obj: Order | None = None
    ) -> bool:
        """Model permission, and may manage the order."""
        if not super().has_delete_permission(request, obj):
            return False
        return obj is None or can_manage_order(request.user, obj)


class AddToOrderForm(forms.Form):
    """Target of the "Add to order…" action."""

    order = forms.ModelChoiceField(
        queryset=Order.objects.none(),
        widget=UnfoldAdminSelectWidget,
        help_text="Draft and open orders you may change.",
    )

    def __init__(
        self, *args: object, orders: QuerySet[Order], **kwargs: object
    ) -> None:
        """Offer *orders*."""
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self.fields["order"].queryset = orders  # type: ignore[attr-defined]


class AddToOrderMixin:
    """The sample changelist action "Add to order…"."""

    @admin.action(description="Add to order…", permissions=["change"])
    def add_to_order(
        self,
        request: AuthenticatedHttpRequest,
        queryset: QuerySet[Sample],
    ) -> HttpResponse | None:
        """Put the selected samples into a draft or open order."""
        orders = _manageable_orders(request)
        if not orders.exists():
            self.message_user(  # type: ignore[attr-defined]
                request,
                "There is no draft or open order you may change. Create the"
                " order first.",
                messages.WARNING,
            )
            return None
        samples = list(queryset.select_related("project", "location__project"))
        if "_apply_order" in request.POST:
            form = AddToOrderForm(request.POST, orders=orders)
            if form.is_valid():
                self._add_all(request, form.cleaned_data["order"], samples)
                return None
        else:
            form = AddToOrderForm(orders=orders)
        return TemplateResponse(
            request,
            "admin/action_form.html",
            {
                **self.admin_site.each_context(request),  # type: ignore[attr-defined]
                "title": "Add to order",
                "intro": f"Add {len(samples)} selected sample(s) to an order.",
                "objects": samples,
                "apply_name": "_apply_order",
                "submit_label": "Add",
                "action_name": "add_to_order",
                "form": form,
                "action_checkbox_name": ACTION_CHECKBOX_NAME,
                "opts": self.model._meta,  # type: ignore[attr-defined]
                "media": self.media + form.media,  # type: ignore[attr-defined]
            },
        )

    def _add_all(
        self,
        request: AuthenticatedHttpRequest,
        order: Order,
        samples: list[Sample],
    ) -> None:
        """Add each sample and report what was added and what was not."""
        present = set(order.items.values_list("sample_id", flat=True))  # pyright: ignore[reportAttributeAccessIssue]  # reverse FK related_name accessor
        added = 0
        problems: list[str] = []
        for sample in samples:
            if sample.pk in present:
                continue
            if not may_add_sample(request.user, order, sample):
                problems.append(f"{sample}: no permission")
                continue
            try:
                OrderItem.objects.create(order=order, sample=sample)
            except ValidationError as exc:
                problems.append(f"{sample}: {' '.join(exc.messages)}")
                continue
            added += 1
        if added:
            self.message_user(  # type: ignore[attr-defined]
                request,
                f"{added} sample(s) added to order {order}.",
                messages.SUCCESS,
            )
        if problems:
            self.message_user(  # type: ignore[attr-defined]
                request,
                "Not added: " + "; ".join(problems),
                messages.WARNING,
            )


def _manageable_orders(request: HttpRequest) -> QuerySet[Order]:
    """Draft and open orders the user may change."""
    candidates = visible_orders(
        request.user,
        Order.objects.filter(status__in=[Order.DRAFT, Order.OPEN]),
    )
    ids = [o.pk for o in candidates if can_manage_order(request.user, o)]
    return Order.objects.filter(pk__in=ids)


admin.site.register(Order, OrderAdmin)
