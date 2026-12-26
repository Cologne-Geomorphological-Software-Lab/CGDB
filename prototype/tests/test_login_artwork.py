"""The login page gets the artwork of the installed major version (#453)."""

from __future__ import annotations

from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from prototype.login_artwork import LOGIN_ARTWORK, MAJOR_VERSION, current_artwork

# The test settings empty STATICFILES_DIRS; settings.py serves static/.
_STATIC = Path(settings.BASE_DIR) / "static"


class ArtworkTest(SimpleTestCase):
    def test_current_major_version_has_artwork(self) -> None:
        # A major release without an entry would fail every login page.
        self.assertIn(MAJOR_VERSION, LOGIN_ARTWORK)

    def test_images_exist(self) -> None:
        for artwork in LOGIN_ARTWORK.values():
            for path in (artwork.day_image, artwork.night_image):
                self.assertTrue((_STATIC / path).is_file(), path)


class LoginContextTest(TestCase):
    def test_login_page_gets_the_artwork(self) -> None:
        # admin:login is /login/, where urls.py puts throttled_admin_login first.
        response = self.client.get(reverse("admin:login"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["login_artwork"], current_artwork())
