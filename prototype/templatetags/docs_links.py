"""Links from the admin pages into the published documentation (#409)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from django import template

from prototype.unfold_settings import DOCS_URL

if TYPE_CHECKING:
    from django.db.models.options import Options

register = template.Library()


@register.simple_tag
def field_reference_url(opts: Options) -> str:
    """The model's table in the field reference of the data model page.

    The anchor is the one the docs' model-fields directive gives the table.
    """
    return (
        f"{DOCS_URL}reference/models.html"
        f"#fields-{opts.app_label}-{opts.model_name}"
    )
