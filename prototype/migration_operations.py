"""Migration operations of CGDB's own."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from django.db.migrations.operations.base import Operation

if TYPE_CHECKING:
    from django.db.backends.base.schema import BaseDatabaseSchemaEditor
    from django.db.migrations.state import ProjectState


class AlterFieldTexts(Operation):
    """Change verbose_name and help_text of several fields of one model.

    The texts exist only in the migration state, not in the database. Django's
    AlterField reloads the model and every related model once per field; the
    migration tests replay all migrations, and over a hundred text changes (#409)
    made the test suite several minutes slower. This operation reloads the
    model once.
    """

    reversible = True
    reduces_to_sql = False

    def __init__(
        self, model_name: str, fields: dict[str, dict[str, str]]
    ) -> None:
        """Take the model and, per field name, the texts to set."""
        self.model_name = model_name
        self.fields = fields

    def deconstruct(self) -> tuple[str, list[Any], dict[str, Any]]:
        """Write the operation into a migration file."""
        return (
            self.__class__.__name__,
            [],
            {"model_name": self.model_name, "fields": self.fields},
        )

    def state_forwards(self, app_label: str, state: ProjectState) -> None:
        """Set the texts on copies of the fields, then reload the model once."""
        model_key = (app_label, self.model_name.lower())
        model_state = state.models[model_key]
        for name, texts in self.fields.items():
            # Rebuilt from its arguments, as Field.clone() does: deconstruct()
            # reads the label from a private attribute, not verbose_name.
            field = model_state.fields[name]
            _, _, args, kwargs = field.deconstruct()
            model_state.fields[name] = field.__class__(
                *args, **{**kwargs, **texts}
            )
        # The texts do not affect related models, so their reload can wait.
        state.reload_model(*model_key, delay=True)

    def database_forwards(
        self,
        app_label: str,
        schema_editor: BaseDatabaseSchemaEditor,
        from_state: ProjectState,
        to_state: ProjectState,
    ) -> None:
        """Nothing to do in the database."""

    def database_backwards(
        self,
        app_label: str,
        schema_editor: BaseDatabaseSchemaEditor,
        from_state: ProjectState,
        to_state: ProjectState,
    ) -> None:
        """Nothing to do in the database."""

    def describe(self) -> str:
        """One line for the migrate output."""
        return f"Alter the texts of {len(self.fields)} fields on {self.model_name}"

    @property
    def migration_name_fragment(self) -> str:
        """Name part for a migration that holds only this operation."""
        return f"alter_{self.model_name.lower()}_field_texts"
