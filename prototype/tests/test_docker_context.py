"""The demo image's build context holds every CGDB app.

.dockerignore is an allowlist: a directory missing from it stays out of
the image, and the demo then fails at startup with ModuleNotFoundError.
That happened to logistics. The demo workflow runs only when Docker files
or dependencies change, so this check runs with the normal tests.
"""

from __future__ import annotations

from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.test import SimpleTestCase

ROOT = Path(settings.BASE_DIR)


def _allowed_directories() -> set[str]:
    """Return the top-level directories .dockerignore lets in."""
    lines = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    return {
        line[1:].rstrip("/")
        for line in lines
        if line.startswith("!") and line.endswith("/")
    }


class DockerContextTest(SimpleTestCase):
    """Every app of this repository is in the image."""

    def test_every_own_app_is_allowed(self) -> None:
        own_apps = {
            Path(config.path).name
            for config in apps.get_app_configs()
            if Path(config.path).parent == ROOT
        }
        self.assertIn("prototype", own_apps)
        missing = own_apps - _allowed_directories()
        self.assertFalse(
            missing,
            f"Add these apps to .dockerignore as !<app>/: {sorted(missing)}",
        )
