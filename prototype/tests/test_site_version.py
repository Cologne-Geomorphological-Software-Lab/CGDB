"""Only superusers see the exact version beside the site name (#480)."""

from __future__ import annotations

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from prototype.login_artwork import VERSION, current_artwork


class SiteVersionTest(TestCase):
    """The admin start page with and without superuser status."""

    def setUp(self) -> None:
        self.shown = f"v{VERSION} \u201c{current_artwork().codename}\u201d"

    def test_superuser_sees_the_version(self) -> None:
        user = User.objects.create_superuser("admin", password="x")
        self.client.force_login(user)
        response = self.client.get(reverse("admin:index"))
        self.assertContains(response, self.shown)

    def test_staff_user_does_not_see_the_version(self) -> None:
        user = User.objects.create_user("staff", password="x", is_staff=True)
        self.client.force_login(user)
        response = self.client.get(reverse("admin:index"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, VERSION)

    def test_login_page_does_not_show_the_version(self) -> None:
        response = self.client.get(reverse("admin:login"))
        self.assertNotContains(response, VERSION)
