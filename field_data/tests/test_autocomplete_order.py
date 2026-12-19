"""The autocomplete lists of locations, layers and samples have a fixed order.

Django's autocomplete pages through the target admin's queryset, 20 hits a
page. Without an ordering the database may return the rows in a different
order for each page, so a hit could appear twice or not at all (#428).
"""

import warnings

from django.contrib.auth.models import User
from django.core.paginator import UnorderedObjectListWarning
from django.test import TestCase
from django.urls import reverse

from field_data.models import Layer, Location, Sample
from prototype.models import Project

# Created in this order, so that creation order (pk) and identifier order
# differ; 25 entries fill more than one page of 20.
_IDENTIFIERS = [f"ID{n:02d}" for n in range(25)][::-1]


class AutocompleteOrderTest(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin_user = User.objects.create_superuser(
            username="order_admin", password="pw", email="order@test.com"
        )
        project = Project.objects.create(
            title="Order Project", label="ORD", status="ACTIVE"
        )
        cls.locations = [
            Location.objects.create(
                identifier=identifier, data_source="internal", project=project
            )
            for identifier in _IDENTIFIERS
        ]
        first, second = cls.locations[1], cls.locations[0]  # ID23, ID24
        cls.layers = [
            Layer.objects.create(location=location, identifier=number)
            for number in range(13, 0, -1)
            for location in (second, first)
        ]
        cls.samples = [
            Sample.objects.create(
                identifier=identifier, project=project, location=first
            )
            for identifier in _IDENTIFIERS
        ]

    def setUp(self) -> None:
        self.client.force_login(self.admin_user)

    def _all_pages(self, field_name: str) -> list[str]:
        """The ids the sample form's autocomplete offers, page by page."""
        ids: list[str] = []
        page = 1
        while True:
            with warnings.catch_warnings():
                warnings.simplefilter("error", UnorderedObjectListWarning)
                response = self.client.get(
                    reverse("admin:autocomplete"),
                    {
                        "app_label": "field_data",
                        "model_name": "sample",
                        "field_name": field_name,
                        "term": "",
                        "page": str(page),
                    },
                )
            self.assertEqual(response.status_code, 200)
            data = response.json()
            ids += [item["id"] for item in data["results"]]
            if not data["pagination"]["more"]:
                return ids
            page += 1

    def test_locations_by_identifier(self) -> None:
        expected = sorted(self.locations, key=lambda loc: loc.identifier)
        self.assertEqual(
            self._all_pages("location"), [str(loc.pk) for loc in expected]
        )

    def test_layers_by_location_then_number(self) -> None:
        expected = sorted(
            self.layers,
            key=lambda layer: (layer.location.identifier, layer.identifier),
        )
        self.assertEqual(
            self._all_pages("layer"), [str(layer.pk) for layer in expected]
        )

    def test_samples_by_identifier(self) -> None:
        expected = sorted(self.samples, key=lambda sample: sample.identifier)
        self.assertEqual(
            self._all_pages("parent"), [str(sample.pk) for sample in expected]
        )

    def test_change_lists_stay_newest_first(self) -> None:
        for name, objects in (
            ("location", self.locations),
            ("layer", self.layers),
            ("sample", self.samples),
        ):
            with self.subTest(name=name):
                response = self.client.get(
                    reverse(f"admin:field_data_{name}_changelist")
                )
                self.assertEqual(response.status_code, 200)
                shown = [obj.pk for obj in response.context["cl"].result_list]
                newest_first = sorted((obj.pk for obj in objects), reverse=True)
                self.assertEqual(shown, newest_first[: len(shown)])
