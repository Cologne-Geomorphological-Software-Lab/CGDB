"""Tests for the deploy management command."""

from __future__ import annotations

import os
import sys
import tempfile
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import MagicMock, patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

_MAINT = "orchestration.dagster_home.maintenance_jobs"


def _proc(stdout: str = "", returncode: int = 0) -> SimpleNamespace:
    return SimpleNamespace(stdout=stdout, returncode=returncode)


def _subprocess_side_effect(
    *,
    dirty: bool = False,
    service_status: str = "active",
    service_exists: bool = True,
):
    """Return a subprocess.run stand-in that answers based on the argv it's given."""

    def _side_effect(cmd, **_kwargs):
        if cmd[:2] == ["git", "status"]:
            return _proc(stdout="M some_file.py\n" if dirty else "")
        if cmd[:2] == ["systemctl", "show"]:
            return _proc(stdout="loaded" if service_exists else "not-found")
        if cmd[:2] == ["systemctl", "is-active"]:
            return _proc(stdout=service_status)
        return _proc()

    return _side_effect


class DeployCommandTests(TestCase):
    def test_full_sequence_runs_in_expected_order(self):
        """Backup, then sync, then migrate, then restarts, then health checks.

        git pull is deliberately not part of this command -- it's a
        separate manual step the operator runs beforehand with their own
        git credentials (see the deploy command's module docstring)."""
        order: list[str] = []
        subprocess_run = MagicMock(side_effect=_subprocess_side_effect())

        def _tracking_subprocess(cmd, **kwargs):
            if cmd[:2] == ["uv", "sync"]:
                order.append("uv sync")
            elif cmd[:2] == ["sudo", "systemctl"]:
                order.append(f"restart {cmd[-1]}")
            elif cmd[:2] == ["systemctl", "is-active"]:
                order.append(f"health-check {cmd[-1]}")
            return _subprocess_side_effect()(cmd, **kwargs)

        subprocess_run.side_effect = _tracking_subprocess

        def _backup_sqlite(log, db, output_dir, timestamp):
            order.append("backup")
            return f"{output_dir}/backup_{timestamp}.sqlite3.gz"

        def _tracking_call_command(name, *args, **kwargs):
            order.append(name)

        stdout_io, stderr_io = StringIO(), StringIO()
        with (
            patch(
                "prototype.management.commands.deploy.subprocess.run",
                subprocess_run,
            ),
            patch(
                "prototype.management.commands.deploy.call_command",
                side_effect=_tracking_call_command,
            ),
            patch("builtins.input", return_value="y"),
            patch(f"{_MAINT}._is_sqlite", return_value=True),
            patch(f"{_MAINT}._backup_sqlite", side_effect=_backup_sqlite),
        ):
            call_command("deploy", stdout=stdout_io, stderr=stderr_io)

        assert order == [
            "backup",
            "uv sync",
            "migrate",
            "move_protected_media",
            "collectstatic",
            "restart apache2",
            "restart cgdb-dagster-daemon",
            "health-check apache2",
            "health-check cgdb-dagster-daemon",
        ]
        assert "Deployment complete" in stdout_io.getvalue()

    def test_yes_skips_confirmation_prompt(self):
        subprocess_run = MagicMock(side_effect=_subprocess_side_effect())
        with (
            patch(
                "prototype.management.commands.deploy.subprocess.run",
                subprocess_run,
            ),
            patch("prototype.management.commands.deploy.call_command"),
            patch("builtins.input") as mock_input,
            patch(f"{_MAINT}._is_sqlite", return_value=True),
            patch(f"{_MAINT}._backup_sqlite", return_value="backup.gz"),
        ):
            call_command("deploy", "--yes", stdout=StringIO(), stderr=StringIO())

        mock_input.assert_not_called()

    def test_declining_confirmation_aborts_before_any_effect(self):
        stdout_io, stderr_io = StringIO(), StringIO()
        subprocess_run = MagicMock(side_effect=_subprocess_side_effect())

        with (
            patch(
                "prototype.management.commands.deploy.subprocess.run",
                subprocess_run,
            ),
            patch(
                "prototype.management.commands.deploy.call_command"
            ) as mock_call_command,
            patch("builtins.input", return_value="n"),
        ):
            call_command("deploy", stdout=stdout_io, stderr=stderr_io)

        subprocess_run.assert_not_called()
        mock_call_command.assert_not_called()
        assert "Aborted" in stdout_io.getvalue()

    def test_dry_run_executes_no_effectful_step(self):
        stdout_io, stderr_io = StringIO(), StringIO()
        subprocess_run = MagicMock(side_effect=_subprocess_side_effect())

        with (
            patch(
                "prototype.management.commands.deploy.subprocess.run",
                subprocess_run,
            ),
            patch(
                "prototype.management.commands.deploy.call_command"
            ) as mock_call_command,
            patch("builtins.input") as mock_input,
        ):
            call_command("deploy", "--dry-run", stdout=stdout_io, stderr=stderr_io)

        mock_input.assert_not_called()
        mock_call_command.assert_not_called()
        # Only read-only checks run for real in dry-run mode: the
        # working-tree check and the per-service systemd LoadState probe
        # (needed to decide what to skip -- see _service_exists). Nothing
        # effectful (restarts, uv sync, npm build) actually executes.
        effectful_calls = [
            c
            for c in subprocess_run.call_args_list
            if c.args[0][:2] not in (["git", "status"], ["systemctl", "show"])
        ]
        assert effectful_calls == []
        stdout = stdout_io.getvalue()
        assert "uv sync" in stdout
        assert "Would run: manage.py move_protected_media" in stdout
        assert "Would run: sudo systemctl restart apache2" in stdout
        assert "Would check apache2 is active" in stdout

    def test_dirty_working_tree_aborts_before_backup(self):
        stdout_io, stderr_io = StringIO(), StringIO()
        subprocess_run = MagicMock(
            side_effect=_subprocess_side_effect(dirty=True)
        )

        with (
            patch(
                "prototype.management.commands.deploy.subprocess.run",
                subprocess_run,
            ),
            patch("builtins.input", return_value="y"),
            patch(f"{_MAINT}._is_sqlite", return_value=True),
            patch(f"{_MAINT}._backup_sqlite") as mock_backup_sqlite,
        ):
            with self.assertRaises(CommandError):
                call_command("deploy", stdout=stdout_io, stderr=stderr_io)

        mock_backup_sqlite.assert_not_called()

    def test_migration_failure_reports_backup_path_and_skips_restarts(self):
        stdout_io, stderr_io = StringIO(), StringIO()
        subprocess_run = MagicMock(side_effect=_subprocess_side_effect())

        with (
            patch(
                "prototype.management.commands.deploy.subprocess.run",
                subprocess_run,
            ),
            patch(
                "prototype.management.commands.deploy.call_command",
                side_effect=RuntimeError("migration exploded"),
            ),
            patch(f"{_MAINT}._is_sqlite", return_value=True),
            patch(
                f"{_MAINT}._backup_sqlite",
                return_value="/media/maintenance/backup_20260101_000000.sqlite3.gz",
            ),
        ):
            with self.assertRaises(RuntimeError):
                call_command("deploy", "--yes", stdout=stdout_io, stderr=stderr_io)

        stderr = stderr_io.getvalue()
        assert "Migration failed" in stderr
        assert "backup_20260101_000000.sqlite3.gz" in stderr
        restart_calls = [
            c
            for c in subprocess_run.call_args_list
            if c.args[0][:2] == ["sudo", "systemctl"]
        ]
        assert restart_calls == []

    def test_inactive_service_after_restart_is_reported(self):
        stdout_io, stderr_io = StringIO(), StringIO()
        subprocess_run = MagicMock(
            side_effect=_subprocess_side_effect(service_status="failed")
        )

        with (
            patch(
                "prototype.management.commands.deploy.subprocess.run",
                subprocess_run,
            ),
            patch("prototype.management.commands.deploy.call_command"),
            patch("builtins.input", return_value="y"),
            patch(f"{_MAINT}._is_sqlite", return_value=True),
            patch(f"{_MAINT}._backup_sqlite", return_value="backup.gz"),
        ):
            call_command("deploy", stdout=stdout_io, stderr=stderr_io)

        stderr = stderr_io.getvalue()
        assert "apache2 is not active after restart" in stderr
        assert "cgdb-dagster-daemon is not active after restart" in stderr

    def test_missing_systemd_unit_is_skipped_not_fatal(self):
        """A service with no installed systemd unit (e.g. the optional
        Dagster daemon on a server that doesn't use it) is skipped with a
        warning instead of aborting the whole deploy."""
        stdout_io, stderr_io = StringIO(), StringIO()
        subprocess_run = MagicMock(
            side_effect=_subprocess_side_effect(service_exists=False)
        )

        with (
            patch(
                "prototype.management.commands.deploy.subprocess.run",
                subprocess_run,
            ),
            patch("prototype.management.commands.deploy.call_command"),
            patch("builtins.input", return_value="y"),
            patch(f"{_MAINT}._is_sqlite", return_value=True),
            patch(f"{_MAINT}._backup_sqlite", return_value="backup.gz"),
        ):
            call_command("deploy", stdout=stdout_io, stderr=stderr_io)

        stdout = stdout_io.getvalue()
        assert "Skipping apache2, cgdb-dagster-daemon" in stdout
        assert "no systemd unit found" in stdout
        assert "Deployment complete" in stdout
        restart_calls = [
            c
            for c in subprocess_run.call_args_list
            if c.args[0][:2] == ["sudo", "systemctl"]
        ]
        assert restart_calls == []

    def test_healthy_services_reported_active(self):
        stdout_io, stderr_io = StringIO(), StringIO()
        subprocess_run = MagicMock(side_effect=_subprocess_side_effect())

        with (
            patch(
                "prototype.management.commands.deploy.subprocess.run",
                subprocess_run,
            ),
            patch("prototype.management.commands.deploy.call_command"),
            patch("builtins.input", return_value="y"),
            patch(f"{_MAINT}._is_sqlite", return_value=True),
            patch(f"{_MAINT}._backup_sqlite", return_value="backup.gz"),
        ):
            call_command("deploy", stdout=stdout_io, stderr=stderr_io)

        stdout = stdout_io.getvalue()
        assert "apache2: active" in stdout
        assert "cgdb-dagster-daemon: active" in stdout
        assert stderr_io.getvalue() == ""


class DeployInterpreterTests(TestCase):
    """`uv sync` keeps the interpreter the deployment runs on.

    .python-version would otherwise make it rebuild the venv on a Python
    that mod_wsgi is not linked against (#306)."""

    def _deploy(
        self,
        *args: str,
        uv_python: str | None = None,
        euid: int = 1000,
        subprocess_run: MagicMock | None = None,
    ):
        """Run deploy; return its output and the subprocess.run mock.

        *euid* is the effective user id the command sees; os.geteuid does
        not exist on Windows, hence create=True.
        """
        env = {k: v for k, v in os.environ.items() if k != "UV_PYTHON"}
        if uv_python is not None:
            env["UV_PYTHON"] = uv_python
        if subprocess_run is None:
            subprocess_run = MagicMock(side_effect=_subprocess_side_effect())
        stdout_io = StringIO()
        with (
            patch.dict(os.environ, env, clear=True),
            patch("os.geteuid", return_value=euid, create=True),
            patch(
                "prototype.management.commands.deploy.subprocess.run",
                subprocess_run,
            ),
            patch("prototype.management.commands.deploy.call_command"),
            patch(f"{_MAINT}._is_sqlite", return_value=True),
            patch(f"{_MAINT}._backup_sqlite", return_value="backup.gz"),
        ):
            call_command(
                "deploy", "--yes", *args, stdout=stdout_io, stderr=StringIO()
            )
        return stdout_io.getvalue(), subprocess_run

    def _sync_env(self, subprocess_run: MagicMock) -> dict[str, str]:
        (call,) = [
            c
            for c in subprocess_run.call_args_list
            if c.args[0] == ["uv", "sync"]
        ]
        return call.kwargs["env"]

    def test_sync_uses_the_running_interpreter(self):
        _, subprocess_run = self._deploy()
        env = self._sync_env(subprocess_run)
        assert env["UV_PYTHON"] == str(Path(sys.executable).resolve())
        # Added to the environment, not replacing it: uv needs PATH.
        assert env["PATH"] == os.environ["PATH"]

    def test_symlinked_venv_python_is_resolved_to_its_base(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve() / "python3.14"
            base.touch()
            link = Path(tmp) / "venv-python"
            try:
                link.symlink_to(base)
            except OSError:
                self.skipTest("creating symlinks is not permitted here")
            with patch.object(sys, "executable", str(link)):
                _, subprocess_run = self._deploy()
        assert self._sync_env(subprocess_run)["UV_PYTHON"] == str(base)

    def test_uv_python_set_by_the_operator_wins(self):
        _, subprocess_run = self._deploy(uv_python="/opt/python3.15")
        assert self._sync_env(subprocess_run)["UV_PYTHON"] == "/opt/python3.15"

    def test_root_without_uv_python_on_a_private_interpreter_aborts(self):
        private = "/root/.local/share/uv/python/cpython-3.14/bin/python3.14"
        subprocess_run = MagicMock(side_effect=_subprocess_side_effect())
        with (
            patch.object(sys, "executable", private),
            self.assertRaises(CommandError) as ctx,
        ):
            self._deploy(euid=0, subprocess_run=subprocess_run)
        message = str(ctx.exception)
        assert str(Path(private).resolve()) in message
        assert "UV_PYTHON=/usr/bin/python3" in message
        assert all(
            c.args[0] != ["uv", "sync"] for c in subprocess_run.call_args_list
        )

    def test_root_with_uv_python_deploys(self):
        private = "/root/.local/share/uv/python/cpython-3.14/bin/python3.14"
        with patch.object(sys, "executable", private):
            _, subprocess_run = self._deploy(
                euid=0, uv_python="/usr/bin/python3"
            )
        env = self._sync_env(subprocess_run)
        assert env["UV_PYTHON"] == "/usr/bin/python3"

    def test_non_root_deploys_on_its_own_interpreter(self):
        private = "/home/deploy/.local/bin/python3.14"
        with patch.object(sys, "executable", private):
            _, subprocess_run = self._deploy(euid=1000)
        env = self._sync_env(subprocess_run)
        assert env["UV_PYTHON"] == str(Path(private).resolve())

    @skipUnless(os.name == "posix", "needs POSIX permission bits")
    def test_root_on_a_system_interpreter_deploys(self):
        with tempfile.TemporaryDirectory() as tmp:
            bindir = Path(tmp).resolve() / "bin"
            bindir.mkdir()
            python = bindir / "python3"
            python.touch()
            # TemporaryDirectory creates 700; open it up like /usr/bin.
            for part in (bindir.parent, bindir, python):
                part.chmod(0o755)
            with patch.object(sys, "executable", str(python)):
                _, subprocess_run = self._deploy(euid=0)
        assert self._sync_env(subprocess_run)["UV_PYTHON"] == str(python)

    def test_dry_run_prints_the_interpreter(self):
        output, _ = self._deploy("--dry-run", uv_python="/opt/python3.15")
        assert "Would run: UV_PYTHON=/opt/python3.15 uv sync" in output


class StaffWithoutRoleWarningTests(TestCase):
    """Since 2.0.2, access to project data needs a role group (Viewer,
    Researcher or Principal Investigator). deploy names the staff users who
    would lose access, before the operator confirms."""

    def _deploy_output(self, *, answer: str = "n") -> str:
        stdout_io = StringIO()
        with (
            patch(
                "prototype.management.commands.deploy.subprocess.run",
                MagicMock(side_effect=_subprocess_side_effect()),
            ),
            patch("prototype.management.commands.deploy.call_command"),
            patch("builtins.input", return_value=answer),
        ):
            call_command("deploy", stdout=stdout_io, stderr=StringIO())
        return stdout_io.getvalue()

    def test_staff_without_any_group_is_listed_before_confirmation(self):
        from django.contrib.auth.models import User

        User.objects.create_user(username="orphan_staff", is_staff=True)
        output = self._deploy_output(answer="n")
        assert "orphan_staff" in output
        assert "lose access" in output
        # Shown before the prompt, so the operator can still abort.
        assert output.index("orphan_staff") < output.index("Aborted")

    def test_users_who_keep_access_are_not_listed(self):
        from django.contrib.auth.models import Group, Permission, User

        from prototype.permissions import create_permission_groups

        create_permission_groups()
        viewer = User.objects.create_user(username="has_role", is_staff=True)
        viewer.groups.add(Group.objects.get(name="Viewer"))
        domain = User.objects.create_user(username="has_domain", is_staff=True)
        domain.groups.add(Group.objects.get(name="Luminescence"))
        direct = User.objects.create_user(username="has_direct", is_staff=True)
        direct.user_permissions.add(
            Permission.objects.get(codename="view_location")
        )
        User.objects.create_superuser(username="root", password="pw")
        User.objects.create_user(username="not_staff")
        User.objects.create_user(
            username="inactive_staff", is_staff=True, is_active=False
        )

        output = self._deploy_output()
        for name in (
            "has_role",
            "has_domain",
            "has_direct",
            "root",
            "not_staff",
            "inactive_staff",
        ):
            assert name not in output, name
        assert "lose access" not in output
