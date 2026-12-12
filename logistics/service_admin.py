"""Order actions for incoming service orders (#364).

"Receive samples…" creates the samples a client sent, from a pasted or
uploaded list of the client's identifiers. "Return samples to client"
records that they went back. "Export for client…" downloads the samples
and their measurements. All three need an incoming service order the user
may manage.
"""

from __future__ import annotations

import csv
import io
from typing import TYPE_CHECKING, Any

from django import forms
from django.contrib import admin, messages
from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
from django.http import HttpResponse
from django.template.response import TemplateResponse
from unfold.widgets import (
    UnfoldAdminFileFieldWidget,
    UnfoldAdminSelectWidget,
    UnfoldAdminTextareaWidget,
)

from . import export, services
from .access import can_manage_order
from .models import Order, StorageLocation

if TYPE_CHECKING:
    from django.contrib.admin import ModelAdmin
    from django.db.models import QuerySet

    from prototype.mixins import AuthenticatedHttpRequest
    from prototype.models import Researcher

    _Base = ModelAdmin[Order]
else:
    _Base = object


def _first_column(upload: Any) -> list[str]:  # noqa: ANN401  # Django's UploadedFile
    """Return the first column of an uploaded text or CSV file.

    A first row that reads "identifier" is a header and is left out.
    """
    text = upload.read().decode("utf-8-sig")
    rows = [row[0] for row in csv.reader(io.StringIO(text)) if row]
    if rows and rows[0].strip().lower() == "identifier":
        rows = rows[1:]
    return rows


class ReceiveSamplesForm(forms.Form):
    """The client's identifiers and where the samples are stored."""

    identifiers = forms.CharField(
        required=False,
        widget=UnfoldAdminTextareaWidget,
        help_text="One identifier per line, as the client wrote it.",
    )
    file = forms.FileField(
        required=False,
        widget=UnfoldAdminFileFieldWidget,
        help_text="Or a text or CSV file; its first column is read.",
    )
    to_storage = forms.ModelChoiceField(
        queryset=StorageLocation.objects.all(),
        widget=UnfoldAdminSelectWidget,
        label="Store in",
    )

    def clean(self) -> dict[str, Any]:
        """Collect the identifiers from the text field and the file."""
        cleaned: dict[str, Any] = super().clean() or {}
        lines = (cleaned.get("identifiers") or "").splitlines()
        upload = cleaned.get("file")
        if upload is not None:
            lines += _first_column(upload)
        if not any(line.strip() for line in lines):
            msg = "Paste the identifiers or upload a file."
            raise forms.ValidationError(msg)
        cleaned["identifier_list"] = lines
        return cleaned


class ExportForm(forms.Form):
    """The format of the export."""

    format = forms.ChoiceField(widget=UnfoldAdminSelectWidget)

    def __init__(self, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401  # passed on to Django
        """Offer xlsx only if openpyxl is installed."""
        super().__init__(*args, **kwargs)
        choices = [(export.CSV, "ZIP of CSV files")]
        if export.xlsx_available():
            choices.append((export.XLSX, "Excel workbook (xlsx)"))
        self.fields["format"].choices = choices  # type: ignore[attr-defined]


class OrderActionPages(_Base):
    """The intermediate form page that order actions share."""

    def _form_page(
        self,
        request: AuthenticatedHttpRequest,
        order: Order,
        form: forms.Form,
        texts: dict[str, str],
    ) -> TemplateResponse:
        """Render the intermediate form of an action on *order*."""
        return TemplateResponse(
            request,
            "admin/action_form.html",
            {
                **self.admin_site.each_context(request),
                **texts,
                "objects": [order],
                "form": form,
                "action_checkbox_name": ACTION_CHECKBOX_NAME,
                "opts": self.model._meta,
                "media": self.media + form.media,
            },
        )


class ServiceOrderActionsMixin(OrderActionPages):
    """The actions of OrderAdmin for incoming service orders."""

    def _service_orders(
        self, request: AuthenticatedHttpRequest, queryset: QuerySet[Order]
    ) -> list[Order]:
        """Return the selected incoming orders the user may manage."""
        orders = [
            order
            for order in queryset.select_related("project", "organisation")
            if order.direction == Order.INCOMING_SERVICE
            and order.project is not None
            and can_manage_order(request.user, order)
        ]
        if len(orders) < queryset.count():
            self.message_user(
                request,
                "Skipped orders that are no incoming service orders or that"
                " you may not manage.",
                messages.WARNING,
            )
        return orders

    def _single_service_order(
        self, request: AuthenticatedHttpRequest, queryset: QuerySet[Order]
    ) -> Order | None:
        """Return the one selected service order, or None with a message."""
        if queryset.count() != 1:
            self.message_user(
                request, "Select exactly one order.", messages.WARNING
            )
            return None
        orders = self._service_orders(request, queryset)
        return orders[0] if orders else None

    @admin.action(description="Receive samples…", permissions=["change"])
    def receive_samples(
        self, request: AuthenticatedHttpRequest, queryset: QuerySet[Order]
    ) -> HttpResponse | None:
        """Create samples from the client's identifiers."""
        order = self._single_service_order(request, queryset)
        if order is None:
            return None
        if "_apply_receive" in request.POST:
            form = ReceiveSamplesForm(request.POST, request.FILES)
            if form.is_valid():
                self._report_received(
                    request,
                    order,
                    services.receive_samples(
                        order,
                        form.cleaned_data["identifier_list"],
                        form.cleaned_data["to_storage"],
                        by=researcher_of(request),
                    ),
                )
                return None
        else:
            form = ReceiveSamplesForm()
        return self._form_page(
            request,
            order,
            form,
            {
                "title": "Receive samples",
                "intro": (
                    f"Create the samples the client sent for order {order}"
                    f" in project {order.project}."
                ),
                "action_name": "receive_samples",
                "apply_name": "_apply_receive",
                "submit_label": "Receive",
            },
        )

    def _report_received(
        self,
        request: AuthenticatedHttpRequest,
        order: Order,
        result: services.Received,
    ) -> None:
        """Tell the user what was created and what was skipped."""
        self.message_user(
            request,
            f"{len(result.created)} sample(s) received for order {order}.",
            messages.SUCCESS,
        )
        if result.existing:
            self.message_user(
                request,
                "Already in the project, skipped: "
                + ", ".join(result.existing),
                messages.WARNING,
            )
        if result.too_long:
            self.message_user(
                request,
                "Longer than 40 characters, skipped: "
                + ", ".join(result.too_long),
                messages.WARNING,
            )

    @admin.action(
        description="Return samples to client", permissions=["change"]
    )
    def return_to_client(
        self, request: AuthenticatedHttpRequest, queryset: QuerySet[Order]
    ) -> None:
        """Record that the samples of the selected orders went back."""
        for order in self._service_orders(request, queryset):
            count = services.return_samples(order, by=researcher_of(request))
            self.message_user(
                request,
                f"{count} sample(s) of order {order} returned to the client.",
                messages.SUCCESS,
            )

    @admin.action(description="Export for client…", permissions=["change"])
    def export_for_client(
        self, request: AuthenticatedHttpRequest, queryset: QuerySet[Order]
    ) -> HttpResponse | None:
        """Download the samples and measurements of one order."""
        order = self._single_service_order(request, queryset)
        if order is None:
            return None
        if "_apply_export" in request.POST:
            form = ExportForm(request.POST)
            if form.is_valid():
                content, name, content_type = export.order_export(
                    order, request, form.cleaned_data["format"]
                )
                response = HttpResponse(content, content_type=content_type)
                response["Content-Disposition"] = (
                    f'attachment; filename="{name}"'
                )
                return response
        else:
            form = ExportForm()
        return self._form_page(
            request,
            order,
            form,
            {
                "title": "Export for client",
                "intro": (
                    f"Download the samples and measurements of order {order}."
                ),
                "action_name": "export_for_client",
                "apply_name": "_apply_export",
                "submit_label": "Download",
            },
        )


def researcher_of(request: AuthenticatedHttpRequest) -> Researcher | None:
    """Return the researcher of the logged-in user, if there is one."""
    return getattr(request.user, "researcher", None)
