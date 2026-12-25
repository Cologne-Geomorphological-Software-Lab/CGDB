"""Tests for the participating projects migration (field_data 0027, #368).

Locations and transects that already use a campaign of another project
make their project a participating project of that campaign, so they
stay valid under the new rule.
"""

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

_BEFORE = [("field_data", "0026_location_sampling_deprecated")]
_AFTER = [("field_data", "0027_campaign_participating_projects")]


class CampaignParticipatingMigrationTest(TransactionTestCase):
    """Exercises 0027 via MigrationExecutor."""

    def setUp(self) -> None:
        executor = MigrationExecutor(connection)
        executor.migrate(_BEFORE)
        old_apps = executor.loader.project_state(_BEFORE).apps
        Project = old_apps.get_model("prototype", "Project")
        Campaign = old_apps.get_model("field_data", "Campaign")
        Location = old_apps.get_model("field_data", "Location")
        StudyArea = old_apps.get_model("field_data", "StudyArea")
        Transect = old_apps.get_model("field_data", "Transect")

        lead, by_location, by_transect, untouched = (
            Project.objects.create(title=label, label=label, status="ACTIVE")
            for label in ("LEAD01", "LOC01", "TRA01", "NONE01")
        )
        trip = Campaign.objects.create(label="TRIP", project=lead)
        Campaign.objects.create(label="OWN", project=untouched)
        for identifier, project in (("L1", lead), ("L2", by_location), ("L3", by_location)):
            Location.objects.create(
                identifier=identifier,
                data_source="internal",
                project=project,
                campaign=trip,
            )
        Location.objects.create(
            identifier="LIT", data_source="literature", campaign=trip
        )
        area = StudyArea.objects.create(label="Area", project=by_transect)
        Transect.objects.create(
            identifier="T1", study_area=area, campaign=trip, description="x"
        )

        executor = MigrationExecutor(connection)
        executor.migrate(_AFTER)
        self.new_apps = executor.loader.project_state(_AFTER).apps

    def tearDown(self) -> None:
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_projects_in_use_participate(self) -> None:
        Campaign = self.new_apps.get_model("field_data", "Campaign")
        participating = {
            campaign.label: sorted(
                campaign.participating_projects.values_list("label", flat=True)
            )
            for campaign in Campaign.objects.all()
        }
        self.assertEqual(participating, {"TRIP": ["LOC01", "TRA01"], "OWN": []})
