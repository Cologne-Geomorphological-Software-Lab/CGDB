"""The icons and favicons of the admin exist as static files (#450)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from django.conf import settings
from django.test import RequestFactory, SimpleTestCase

from prototype.unfold_settings import UNFOLD

# The test settings empty STATICFILES_DIRS; settings.py serves static/.
_STATIC = Path(settings.BASE_DIR) / "static"


def _static_path(url_of: Callable[[Any], str]) -> str:
    url = url_of(RequestFactory().get("/"))
    return url.removeprefix(settings.STATIC_URL)


class SiteIconTest(SimpleTestCase):
    """A wrong path would show a broken image only in the browser."""

    def test_icons_exist_for_both_themes(self) -> None:
        for theme in ("light", "dark"):
            path = _static_path(UNFOLD["SITE_ICON"][theme])
            self.assertTrue((_STATIC / path).is_file(), path)

    def test_dark_theme_has_its_own_icon(self) -> None:
        icons = UNFOLD["SITE_ICON"]
        self.assertNotEqual(
            _static_path(icons["light"]), _static_path(icons["dark"])
        )

    def test_favicons_exist(self) -> None:
        for favicon in UNFOLD["SITE_FAVICONS"]:
            path = _static_path(favicon["href"])
            self.assertTrue((_STATIC / path).is_file(), path)

    def test_svg_favicon_is_offered(self) -> None:
        types = {favicon["type"] for favicon in UNFOLD["SITE_FAVICONS"]}
        self.assertIn("image/svg+xml", types)
