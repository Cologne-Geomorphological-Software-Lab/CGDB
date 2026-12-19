"""AlterFieldTexts sets field texts in the migration state (#409)."""

from __future__ import annotations

from django.db import models
from django.db.migrations.state import ModelState, ProjectState
from django.test import SimpleTestCase

from prototype.migration_operations import AlterFieldTexts


class AlterFieldTextsStateTest(SimpleTestCase):
    """The texts end up on the fields of the migration state."""

    def test_sets_label_and_help_text(self) -> None:
        state = ProjectState()
        state.add_model(
            ModelState(
                "demo",
                "Thing",
                [
                    ("id", models.AutoField(primary_key=True)),
                    (
                        "size",
                        models.FloatField(null=True, verbose_name="size"),
                    ),
                ],
            )
        )
        AlterFieldTexts(
            "thing",
            {"size": {"verbose_name": "Size [µm]", "help_text": "Mean."}},
        ).state_forwards("demo", state)
        _, _, _, kwargs = (
            state.models["demo", "thing"].fields["size"].deconstruct()
        )
        self.assertEqual(kwargs["verbose_name"], "Size [µm]")
        self.assertEqual(kwargs["help_text"], "Mean.")
        self.assertTrue(kwargs["null"])
