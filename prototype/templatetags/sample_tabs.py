"""A sample's analysis pages: numbers on its tabs, breadcrumbs (#219)."""

from __future__ import annotations

from typing import Any

from django import template
from django.apps import apps
from django.urls import reverse
from django.utils.translation import gettext as _

from field_data.analyses import ANALYSIS_TYPES
from field_data.models import Sample
from prototype.unfold_settings import (
    sample_analysis_counts,
    sample_pk_from_request,
)

register = template.Library()


@register.simple_tag(takes_context=True)
def analysis_tab_count(
    context: dict[str, Any], key: str | None
) -> tuple[int, bool] | None:
    """Rows of the analysis type and "raw data missing", or None.

    None for a tab without an analysis type and on pages without a sample.
    """
    request = context.get("request")
    if request is None or not key:
        return None
    return sample_analysis_counts(request).get(key)


@register.simple_tag(takes_context=True)
def analysis_breadcrumbs(
    context: dict[str, Any], parts: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Unfold's breadcrumbs, with an analysis page placed under its sample.

    Analyses have no app page, so the first part leads to the samples. On a
    sample's analysis tab or one of its measurements the sample follows,
    and the list part leads to the sample's tab instead of all analyses
    (#219). Other pages keep their parts.
    """
    if not parts or "/analysis/" not in (parts[0].get("link") or ""):
        return parts
    samples = {
        "link": reverse("admin:field_data_sample_changelist"),
        "title": _("Samples"),
    }
    request = context.get("request")
    pk = None if request is None else sample_pk_from_request(request)
    sample = (
        None
        if pk is None
        else Sample.objects.filter(pk=pk).only("identifier").first()
    )
    if sample is None:
        return [samples, *parts[1:]]
    return [
        {
            "link": reverse("admin:app_list", args=["field_data"]),
            "title": apps.get_app_config("field_data").verbose_name,
        },
        samples,
        {
            "link": reverse(
                "admin:field_data_sample_change", args=[sample.pk]
            ),
            "title": sample.identifier,
        },
        *(
            {**part, "link": _sample_tab(part.get("link"), sample.pk)}
            for part in parts[1:2]
        ),
        *parts[2:],
    ]


def _sample_tab(changelist: str | None, sample_pk: int) -> str | None:
    """The sample's tab for the link to an analysis type's whole list."""
    for analysis in ANALYSIS_TYPES:
        model_name = apps.get_model(analysis.model)._meta.model_name
        if changelist == reverse(f"admin:analysis_{model_name}_changelist"):
            return reverse(
                f"admin:field_data_sample_{model_name}", args=[sample_pk]
            )
    return changelist
