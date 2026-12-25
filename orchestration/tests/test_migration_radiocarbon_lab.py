"""Export settings naming the radiocarbon lab follow its new field (#471).

Since #407 the lab of a radiocarbon date is the foreign key "organisation".
A DuckDB export setting that still named "lab" made the export fail.
"""

from __future__ import annotations

from typing import Any

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from orchestration.models import DuckDBTableConfig

_BEFORE = ("orchestration", "0006_display_names")
_AFTER = ("orchestration", "0007_radiocarbon_lab_export_fields")


def _targets(executor: MigrationExecutor, node: tuple[str, str]) -> list[Any]:
    """Every other app at its latest migration, orchestration at *node*."""
    leaves = executor.loader.graph.leaf_nodes()
    return [leaf for leaf in leaves if leaf[0] != "orchestration"] + [node]


def _fields(app_label: str, model_name: str) -> tuple[list[str], list[str]]:
    cfg = DuckDBTableConfig.objects.get(
        app_label=app_label, model_name=model_name
    )
    return cfg.include_fields, cfg.exclude_fields


class LabExportFieldsMigrationTest(TransactionTestCase):
    """0007 renames "lab" in the radiocarbon export settings only."""

    def setUp(self) -> None:
        executor = MigrationExecutor(connection)
        before = _targets(executor, _BEFORE)
        executor.migrate(before)
        old_apps = executor.loader.project_state(before).apps
        config = old_apps.get_model("orchestration", "DuckDBTableConfig")
        config.objects.all().delete()
        config.objects.create(
            app_label="analysis",
            model_name="RadiocarbonDating",
            include_fields=["id", "lab", "age", "organisation"],
        )
        # Entered by hand; the export finds the model in any case.
        config.objects.create(
            app_label="analysis",
            model_name="radiocarbondating",
            exclude_fields=["lab"],
        )
        config.objects.create(
            app_label="analysis",
            model_name="LuminescenceDating",
            include_fields=["id", "lab"],
        )
        executor.loader.build_graph()
        executor.migrate(_targets(executor, _AFTER))

    def tearDown(self) -> None:
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_lab_becomes_organisation_once(self) -> None:
        self.assertEqual(
            _fields("analysis", "RadiocarbonDating"),
            (["id", "organisation", "age"], []),
        )

    def test_model_name_in_lower_case_is_found(self) -> None:
        self.assertEqual(
            _fields("analysis", "radiocarbondating"), ([], ["organisation"])
        )

    def test_other_models_are_left_alone(self) -> None:
        self.assertEqual(
            _fields("analysis", "LuminescenceDating"), (["id", "lab"], [])
        )

    def test_reverse_names_lab_again(self) -> None:
        executor = MigrationExecutor(connection)
        before = _targets(executor, _BEFORE)
        executor.migrate(before)
        old_apps = executor.loader.project_state(before).apps
        config = old_apps.get_model("orchestration", "DuckDBTableConfig")
        self.assertEqual(
            {
                cfg.model_name: (cfg.include_fields, cfg.exclude_fields)
                for cfg in config.objects.all()
            },
            {
                "RadiocarbonDating": (["id", "lab", "age"], []),
                "radiocarbondating": ([], ["lab"]),
                "LuminescenceDating": (["id", "lab"], []),
            },
        )
