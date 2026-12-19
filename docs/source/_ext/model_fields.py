"""The ``model-fields`` directive: a model's fields as a table (#409).

``.. model-fields:: analysis.GrainSize`` lists each field the forms show with
its label, help text and choices, read from the model, so the documentation
says what the form says. The table gets the anchor
``fields-<app_label>-<model_name>``, which the admin forms link to.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.apps import apps
from django.utils.text import capfirst
from docutils import nodes
from sphinx.util.docutils import SphinxDirective

if TYPE_CHECKING:
    from django.db.models import Field
    from sphinx.application import Sphinx


def _description(field: Field) -> str:
    text = str(field.help_text)
    if field.choices:
        labels = ", ".join(str(label) for _, label in field.flatchoices)
        text = f"{text} One of: {labels}.".strip()
    return text


def _row(*cells: str) -> nodes.row:
    row = nodes.row()
    for cell in cells:
        entry = nodes.entry()
        entry += nodes.paragraph(text=cell)
        row += entry
    return row


class ModelFieldsDirective(SphinxDirective):
    """Render the editable fields of one model as a two-column table."""

    required_arguments = 1

    def run(self) -> list[nodes.Node]:
        """Build the anchor and the table for the named model."""
        model = apps.get_model(self.arguments[0])
        opts = model._meta
        fields = [
            field
            for field in opts.get_fields()
            if getattr(field, "editable", False)
            and not field.auto_created
            and (field.concrete or field.many_to_many)
        ]
        table = nodes.table()
        group = nodes.tgroup(cols=2)
        table += group
        group += nodes.colspec(colwidth=30)
        group += nodes.colspec(colwidth=70)
        head = nodes.thead()
        head += _row("Field", "Description")
        group += head
        body = nodes.tbody()
        for field in fields:
            body += _row(
                capfirst(str(field.verbose_name)), _description(field)
            )
        group += body
        target = nodes.target(
            "", "", ids=[f"fields-{opts.app_label}-{opts.model_name}"]
        )
        return [target, table]


def setup(app: Sphinx) -> dict[str, bool]:
    """Register the directive."""
    app.add_directive("model-fields", ModelFieldsDirective)
    return {"parallel_read_safe": True}
