"""Help on the sample and measurement forms (#409).

Covers the sample given by a sample's tab, the search widgets and the links
into the documentation.
"""

from __future__ import annotations

from django.contrib.admin.widgets import AutocompleteSelect
from django.urls import reverse
from guardian.shortcuts import assign_perm

from analysis.models import GrainSize
from field_data.models import Sample
from field_data.tests.test_preparation_state import _Setup
from prototype.models import Project
from prototype.templatetags.docs_links import field_reference_url
from prototype.unfold_settings import DOCS_URL


class SampleOnTheFormTest(_Setup):
    """Adding from a sample's tab takes that sample (#409)."""

    def add_url(self, sample: Sample) -> str:
        return reverse(
            "admin:field_data_sample_grainsize_add", args=[sample.pk]
        )

    def test_tab_shows_the_sample_as_text(self) -> None:
        sample = self.sample("FIXED-1")
        self.client.force_login(self.member)
        response = self.client.get(self.add_url(sample))
        form = response.context["adminform"].form
        self.assertNotIn("sample", form.fields)
        self.assertEqual(form.instance.sample, sample)

    def test_adding_from_the_tab_saves_to_its_sample(self) -> None:
        sample = self.sample()
        self.client.force_login(self.member)
        response = self.client.post(self.add_url(sample), {"method": "L"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(GrainSize.objects.get().sample, sample)

    def test_no_adding_to_a_sample_the_user_may_only_view(self) -> None:
        viewed = Project.objects.create(title="Viewed", label="VIE01")
        assign_perm("view_project", self.member, viewed)
        sample = Sample.objects.create(identifier="V", project=viewed)
        self.client.force_login(self.member)
        self.assertEqual(
            self.client.get(self.add_url(sample)).status_code, 403
        )

    def test_change_form_keeps_the_sample_editable(self) -> None:
        """A measurement filed under the wrong sample can be moved."""
        sample = self.sample()
        analysis = GrainSize.objects.create(sample=sample, method="L")
        self.client.force_login(self.member)
        response = self.client.get(
            reverse(
                "admin:field_data_sample_grainsize_change",
                args=[sample.pk, analysis.pk],
            )
        )
        widget = response.context["adminform"].form.fields["sample"].widget
        self.assertIsInstance(widget.widget, AutocompleteSelect)

    def test_list_of_all_rows_adds_with_a_search_field(self) -> None:
        self.client.force_login(self.member)
        response = self.client.get(reverse("admin:analysis_grainsize_add"))
        fields = response.context["adminform"].form.fields
        for name in ("sample", "raw_data"):
            with self.subTest(field=name):
                self.assertIsInstance(
                    fields[name].widget.widget, AutocompleteSelect
                )


class DocumentationLinkTest(_Setup):
    """The sidebar and each form lead into the documentation (#409)."""

    def test_form_links_to_its_fields(self) -> None:
        sample = self.sample()
        self.client.force_login(self.member)
        response = self.client.get(
            reverse("admin:field_data_sample_change", args=[sample.pk])
        )
        url = field_reference_url(Sample._meta)
        self.assertEqual(
            url, f"{DOCS_URL}reference/models.html#fields-field_data-sample"
        )
        self.assertContains(response, f'href="{url}"')
        self.assertContains(
            self.client.get(self.add_url_of_grain_size(sample)),
            "#fields-analysis-grainsize",
        )

    def test_sidebar_links_to_the_documentation(self) -> None:
        self.client.force_login(self.member)
        response = self.client.get(reverse("admin:index"))
        self.assertContains(response, f'href="{DOCS_URL}"')

    def add_url_of_grain_size(self, sample: Sample) -> str:
        return reverse(
            "admin:field_data_sample_grainsize_add", args=[sample.pk]
        )
