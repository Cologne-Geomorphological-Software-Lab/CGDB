"""Tests for the "samples not recorded" data migration (field_data 0026, #367).

A location marked "samples taken" by hand but without a recorded sample
gets the tag "samples not recorded", so the to-do survives the removal of
`Location.sampling` in 3.0.0. Runs the real migration against a real
schema, forwards and backwards.
"""

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

_BEFORE = [("field_data", "0025_field_help_texts")]
_AFTER = [("field_data", "0026_location_sampling_deprecated")]
_TAG = "samples not recorded"


class SamplesNotRecordedMigrationTest(TransactionTestCase):
    """Exercises 0026 via MigrationExecutor."""

    def setUp(self) -> None:
        executor = MigrationExecutor(connection)
        executor.migrate(_BEFORE)
        old_apps = executor.loader.project_state(_BEFORE).apps
        Project = old_apps.get_model("prototype", "Project")
        Location = old_apps.get_model("field_data", "Location")
        Sample = old_apps.get_model("field_data", "Sample")

        project = Project.objects.create(title="Mig", label="MIG01", status="ACTIVE")

        def location(identifier: str, *, sampling: bool, in_project: bool = True):
            return Location.objects.create(
                identifier=identifier,
                data_source="internal",
                project=project if in_project else None,
                sampling=sampling,
            )

        location("UNRECORDED-1", sampling=True)
        location("UNRECORDED-2", sampling=True)
        location("NO-PROJECT", sampling=True, in_project=False)
        recorded = location("RECORDED", sampling=True)
        Sample.objects.create(identifier="S1", project=project, location=recorded)
        location("NOT-MARKED", sampling=False)
        self.project_pk = project.pk

        executor = MigrationExecutor(connection)
        executor.migrate(_AFTER)
        self.new_apps = executor.loader.project_state(_AFTER).apps

    def tearDown(self) -> None:
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())

    def _tagged(self, apps) -> dict[str, int | None]:
        """Identifiers of tagged locations, with the project of their tag."""
        Location = apps.get_model("field_data", "Location")
        return {
            location.identifier: tag.project_id
            for location in Location.objects.all()
            for tag in location.tags.filter(word=_TAG)
        }

    def test_only_marked_locations_without_samples_are_tagged(self) -> None:
        self.assertEqual(
            self._tagged(self.new_apps),
            {
                "UNRECORDED-1": self.project_pk,
                "UNRECORDED-2": self.project_pk,
                "NO-PROJECT": None,
            },
        )

    def test_one_location_tag_per_project(self) -> None:
        Tag = self.new_apps.get_model("field_data", "Tag")
        tags = Tag.objects.filter(word=_TAG)
        self.assertEqual(
            sorted((t.project_id is None, t.content_type.model) for t in tags),
            [(False, "location"), (True, "location")],
        )

    def test_backwards_removes_the_tags(self) -> None:
        executor = MigrationExecutor(connection)
        executor.migrate(_BEFORE)
        old_apps = executor.loader.project_state(_BEFORE).apps
        Tag = old_apps.get_model("field_data", "Tag")
        self.assertFalse(Tag.objects.filter(word=_TAG).exists())
        self.assertEqual(self._tagged(old_apps), {})
