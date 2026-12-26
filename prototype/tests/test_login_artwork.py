"""The login page shows the artwork of the installed major version (#453)."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from django.conf import settings
from django.contrib.admin.forms import AdminAuthenticationForm
from django.templatetags.static import static
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from prototype.login_artwork import (
    LOGIN_ARTWORK,
    MAJOR_VERSION,
    current_artwork,
)

# The test settings empty STATICFILES_DIRS; settings.py serves static/.
_STATIC = Path(settings.BASE_DIR) / "static"


def _full_version() -> str:
    with (Path(settings.BASE_DIR) / "pyproject.toml").open("rb") as file:
        version: str = tomllib.load(file)["project"]["version"]
    return version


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


class LoginPageTest(TestCase):
    def test_page_shows_the_artwork(self) -> None:
        artwork = current_artwork()

        response = self.client.get(reverse("admin:login"))

        for text in (
            static(artwork.day_image),
            static(artwork.night_image),
            f"CGDB {MAJOR_VERSION}</div>",
            artwork.codename,
            artwork.coordinates,
            artwork.landform,
            "<h1>Log in</h1>",
        ):
            with self.subTest(text=text):
                self.assertContains(response, text)

    def test_page_hides_the_full_version(self) -> None:
        # Anyone can open this page; the exact version would point to known
        # vulnerabilities of an installation.
        response = self.client.get(reverse("admin:login"))

        self.assertNotContains(response, _full_version())

    def test_wrong_password_shows_djangos_error(self) -> None:
        response = self.client.post(
            reverse("admin:login"), {"username": "nobody", "password": "wrong"}
        )

        message = AdminAuthenticationForm.error_messages["invalid_login"] % {
            "username": "username"
        }
        self.assertRegex(
            response.content.decode(),
            rf'(?s)role="alert">.*<p>{re.escape(message)}</p>',
        )
