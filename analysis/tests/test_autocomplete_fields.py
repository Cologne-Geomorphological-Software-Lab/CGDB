"""Relations on the analysis forms use autocomplete fields (#215).

The forms used to show raw primary keys for a raw measurement's device or
a generic measurement's series.
"""

from __future__ import annotations

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse


class AutocompleteWidgetTest(TestCase):
    """The forms render these relations as autocomplete fields."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin_user = User.objects.create_superuser(
            username="acf_analysis", password="pw", email="acfa@test.com"
        )

    def test_add_forms_use_autocomplete_fields(self) -> None:
        self.client.force_login(self.admin_user)
        forms = {
            "rawmeasurement": ["device", "accessories", "researcher"],
            "genericmeasurement": ["measurement_series"],
        }
        for model_name, fields in forms.items():
            response = self.client.get(reverse(f"admin:analysis_{model_name}_add"))
            self.assertEqual(response.status_code, 200)
            form = response.context["adminform"].form
            for field in fields:
                with self.subTest(model=model_name, field=field):
                    widget = form.fields[field].widget.widget
                    attrs = widget.build_attrs(widget.attrs)
                    self.assertIn("admin-autocomplete", attrs["class"])
