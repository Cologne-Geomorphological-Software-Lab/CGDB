"""Tests for the list of maintenance runs and the platform check (#190, #250).

Covers the tabs for open and finished runs, the default view on open runs,
the refusal to launch jobs on Windows, and that the Dagster code location
loads on Linux, where CGDB runs.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from typing import Any
from unittest.mock import MagicMock, patch

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from orchestration.models import MaintenanceRun


class _Setup(TestCase):
    """A superuser and one run in each status."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.superuser = User.objects.create_superuser(
            username="runs_super", password="pw"
        )
        cls.runs = {
            status: MaintenanceRun.objects.create(
                job_type="integrity", status=status
            )
            for status in ("pending", "running", "success", "failed")
        }

    def setUp(self) -> None:
        self.client.force_login(self.superuser)
        self.url = reverse("admin:orchestration_maintenancerun_changelist")

    def listed(self, query: str) -> set[str]:
        response = self.client.get(f"{self.url}?{query}")
        self.assertEqual(response.status_code, 200)
        return {run.status for run in response.context["cl"].result_list}


class RunListTest(_Setup):
    """The list opens on the runs still to watch (#190)."""

    def test_list_opens_on_open_runs(self) -> None:
        response = self.client.get(self.url)
        self.assertRedirects(
            response,
            f"{self.url}?status__in=pending%2Crunning",
            fetch_redirect_response=False,
        )

    def test_other_filters_are_kept(self) -> None:
        response = self.client.get(f"{self.url}?job_type__exact=backup")
        self.assertIn("job_type__exact=backup", response["Location"])
        self.assertIn("status__in=", response["Location"])

    def test_tabs_split_open_and_finished(self) -> None:
        self.assertEqual(
            self.listed("status__in=pending,running"), {"pending", "running"}
        )
        self.assertEqual(
            self.listed("status__in=success,failed"), {"success", "failed"}
        )
        self.assertEqual(
            self.listed("status__in=pending,running,success,failed"),
            {"pending", "running", "success", "failed"},
        )

    def test_a_chosen_status_is_not_redirected(self) -> None:
        self.assertEqual(self.listed("status__exact=failed"), {"failed"})

    def test_tabs_are_shown(self) -> None:
        response = self.client.get(
            f"{self.url}?status__in=pending,running", follow=True
        )
        for label in ("Open", "Finished", "All"):
            self.assertContains(response, label)
        self.assertContains(response, "status__in=success,failed")


class WindowsRefusalTest(_Setup):
    """On Windows the action leaves runs pending and names the command."""

    def trigger(self) -> Any:  # noqa: ANN401  # test client response
        return self.client.post(
            f"{self.url}?status__in=pending,running",
            {
                "action": "trigger_maintenance_job",
                "_selected_action": [self.runs["pending"].pk],
            },
            follow=True,
        )

    def test_runs_stay_pending_with_the_command(self) -> None:
        submit = MagicMock()
        with (
            patch("orchestration.admin._dagster_runs_here", return_value=False),
            patch("orchestration.admin._submit_maintenance_run", submit),
        ):
            response = self.trigger()
        submit.assert_not_called()
        run = MaintenanceRun.objects.get(pk=self.runs["pending"].pk)
        self.assertEqual(run.status, "pending")
        messages = [str(m) for m in response.context["messages"]]
        self.assertTrue(
            any(
                "does not run on Windows" in m
                and f"run_maintenance_job integrity --run-id {run.pk}" in m
                for m in messages
            ),
            messages,
        )

    def test_linux_submits(self) -> None:
        with (
            patch("orchestration.admin._dagster_runs_here", return_value=True),
            patch("orchestration.admin._submit_maintenance_run") as submit,
        ):
            self.trigger()
        submit.assert_called_once()


@unittest.skipIf(
    sys.platform == "win32",
    "Dagster cannot load GDAL on Windows (#250); CGDB runs on Linux",
)
class CodeLocationLoadsTest(unittest.TestCase):
    """Dagster loads the jobs as the admin's launch does (#250).

    Runs in CI on Linux. It fails if a Dagster process can no longer import
    CGDB, for example because of a library clash like the one on Windows.
    """

    def test_job_list(self) -> None:
        with tempfile.TemporaryDirectory() as dagster_home:
            env = {**os.environ, "DAGSTER_HOME": dagster_home}
            result = subprocess.run(  # noqa: S603  # fixed command, no user input
                [
                    sys.executable,
                    "-m",
                    "dagster",
                    "job",
                    "list",
                    "-m",
                    "orchestration.dagster_home.repository",
                ],
                cwd=str(settings.BASE_DIR),
                env=env,
                capture_output=True,
                text=True,
                timeout=300,
                check=False,
            )
        self.assertEqual(result.returncode, 0, result.stderr[-3000:])
        self.assertIn("integrity_check_job", result.stdout)
