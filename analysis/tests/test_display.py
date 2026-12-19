"""How measurement results are shown (#409)."""

from __future__ import annotations

from decimal import Decimal

from django.test import SimpleTestCase
from django.urls import reverse

from analysis.display import (
    count_bars,
    distribution_svg,
    format_number,
    format_with_error,
    fraction_bars,
    statistics_table,
    texture_figures,
)
from analysis.models import GrainSize, RadiocarbonDating
from field_data.tests.test_preparation_state import _Setup


class FormatTest(SimpleTestCase):
    """Numbers in the site's format, rounded only for display."""

    def test_missing_value(self) -> None:
        self.assertEqual(format_number(None), "—")
        self.assertEqual(format_with_error(None, Decimal("0.1")), "—")

    def test_rounds_half_up(self) -> None:
        """Django's number_format alone would cut 0.38 to 0.3."""
        self.assertEqual(format_number(0.38, 1), "0.4")
        self.assertEqual(format_number(0.25, 1), "0.3")

    def test_zero_is_a_value(self) -> None:
        """The old helper took 0 for a missing value and showed "—"."""
        self.assertEqual(format_with_error(0, None, 1), "0.0")

    def test_value_with_error_and_places(self) -> None:
        self.assertEqual(
            format_with_error(Decimal("13.9941"), Decimal("0.7812"), 3),
            "13.994 ± 0.781",
        )

    def test_decimal_keeps_its_stored_places(self) -> None:
        self.assertEqual(format_number(Decimal("0.8050")), "0.8050")


def _grain_size(**shares: float) -> GrainSize:
    fields = (
        "clay",
        "fine_silt",
        "medium_silt",
        "coarse_silt",
        "fine_sand",
        "medium_sand",
        "coarse_sand",
        "gravel",
    )
    return GrainSize(**{field: shares.get(field, 0.0) for field in fields})


class GrainSizeDisplayTest(SimpleTestCase):
    """Fractions as bars, texture classes as sums."""

    def test_bars_in_natural_order_with_rounded_shares(self) -> None:
        bars = fraction_bars(_grain_size(clay=0.38, coarse_silt=40.6942))
        self.assertEqual(len(bars), 8)
        self.assertEqual(bars[0].label, "Clay < 2 µm")
        self.assertEqual(bars[0].value, "0.4 %")
        self.assertEqual(bars[3].value, "40.7 %")
        self.assertEqual(bars[-1].label, "Gravel ≥ 2000 µm")

    def test_texture_sums_the_fractions(self) -> None:
        figures = texture_figures(
            _grain_size(fine_silt=9.12, medium_silt=38.26, coarse_silt=40.69)
        )
        self.assertEqual(
            [(f.label, f.value) for f in figures],
            [
                ("Clay", "0.0"),
                ("Silt", "88.1"),
                ("Sand", "0.0"),
                ("Gravel", "0.0"),
            ],
        )

    def test_texture_without_fractions(self) -> None:
        figures = texture_figures(GrainSize())
        self.assertEqual({f.value for f in figures}, {"—"})


class StatisticsTest(SimpleTestCase):
    """Standard and Folk & Ward statistics side by side."""

    def test_one_column_per_statistic(self) -> None:
        table = statistics_table(GrainSize(mean=15.0, fwmean=15.1, mode=12.0))
        self.assertEqual(table.labels[:3], ["Mean", "Median", "Mode"])
        standard, folk_ward = table.rows
        self.assertEqual(
            standard, ("Standard", ["15.0", "—", "12.0", "—", "—", "—"])
        )
        self.assertEqual(folk_ward[1][0], "15.1")
        # Folk & Ward has no mode.
        self.assertEqual(folk_ward[1][2], "—")

    def test_missing_statistics_show_a_dash(self) -> None:
        table = statistics_table(GrainSize())
        self.assertEqual(
            {value for _, values in table.rows for value in values}, {"—"}
        )


class ChartTest(SimpleTestCase):
    """The distribution chart and the bar list of counts."""

    def test_distribution_has_a_hover_target_per_bin(self) -> None:
        svg = distribution_svg([1.0, 10.0, 100.0], [1.0, 2.0, 1.0])
        self.assertEqual(svg.count("<rect "), 3)
        self.assertIn("10.0 µm: 50.00 %, cumulative 75.00 %", svg)
        self.assertEqual(svg.count("<polyline "), 2)
        self.assertIn('role="img"', svg)
        # Bounds outside the measured range are left out.
        self.assertIn(">6.3<", svg)
        self.assertNotIn(">2000<", svg)

    def test_counts_largest_first(self) -> None:
        bars = count_bars([("Betula", 43), ("Pinus", 151), ("Alnus", 43)])
        self.assertEqual([b.label for b in bars], ["Pinus", "Alnus", "Betula"])
        self.assertEqual(bars[0].width, 100.0)


class MeasurementHeaderTest(_Setup):
    """The key figures above a measurement's form."""

    def test_grain_size_shows_fractions_and_chart(self) -> None:
        sample = self.sample()
        analysis = GrainSize.objects.create(
            sample=sample,
            method="L",
            classes=[1.0, 10.0, 100.0],
            measured_data=[1.0, 2.0, 1.0],
        )
        self.client.force_login(self.member)
        response = self.client.get(
            reverse(
                "admin:field_data_sample_grainsize_change",
                args=[sample.pk, analysis.pk],
            )
        )
        summary = response.context["measurement_summary"]
        self.assertEqual(
            [(f.label, f.value) for f in summary["figures"]],
            [
                ("Clay", "25.0"),
                ("Silt", "50.0"),
                ("Sand", "25.0"),
                ("Gravel", "0.0"),
            ],
        )
        self.assertContains(response, "Fractions (DIN EN ISO 14688-1)")
        self.assertContains(response, 'aria-labelledby="gsd-title gsd-desc"')
        # No statistics stored: the card stays, with dashes.
        self.assertContains(response, 'aria-label="Statistics"')

    def test_grain_size_statistics_table(self) -> None:
        sample = self.sample()
        analysis = GrainSize.objects.create(
            sample=sample, method="L", mean=15.0, fwmean=15.1
        )
        self.client.force_login(self.member)
        response = self.client.get(
            reverse(
                "admin:field_data_sample_grainsize_change",
                args=[sample.pk, analysis.pk],
            )
        )
        self.assertContains(response, 'aria-label="Statistics"')
        self.assertContains(response, "15.1")

    def test_statistics_are_not_form_fields(self) -> None:
        """They come from the .$av file or, later, SedStat (#417)."""
        sample = self.sample()
        analysis = GrainSize.objects.create(
            sample=sample, method="L", mean=15.0
        )
        self.client.force_login(self.member)
        response = self.client.get(
            reverse(
                "admin:field_data_sample_grainsize_change",
                args=[sample.pk, analysis.pk],
            )
        )
        fields = response.context["adminform"].form.fields
        self.assertNotIn("mean", fields)
        self.assertNotIn("fwkurt", fields)
        self.assertContains(response, 'aria-label="Statistics"')

    def test_fields_of_a_line_sit_side_by_side(self) -> None:
        """The fieldset_row.html override puts ("age", "age_error") in one grid."""
        sample = self.sample()
        self.client.force_login(self.member)
        page = self.client.get(
            reverse(
                "admin:field_data_sample_radiocarbondating_add",
                args=[sample.pk],
            )
        ).content.decode()
        age = page.index('name="age"')
        grid = page.rindex("md:grid-cols-2", 0, age)
        next_line = page.index("field-line", grid)
        # Both inputs lie in the grid of one line, before the next line starts.
        self.assertLess(page.index('name="age_error"'), next_line)

    def test_radiocarbon_age_with_error(self) -> None:
        sample = self.sample()
        dating = RadiocarbonDating.objects.create(
            sample=sample,
            lab="Other",
            lab_id="L-1",
            age=Decimal("1.5"),
            age_error=Decimal("0.02"),
            data_quality="pending",
        )
        self.client.force_login(self.member)
        response = self.client.get(
            reverse(
                "admin:field_data_sample_radiocarbondating_change",
                args=[sample.pk, dating.pk],
            )
        )
        self.assertContains(response, "1.500 ± 0.020")
        self.assertContains(response, "Pending review")

    def test_add_form_has_no_figures(self) -> None:
        sample = self.sample()
        self.client.force_login(self.member)
        response = self.client.get(
            reverse("admin:field_data_sample_grainsize_add", args=[sample.pk])
        )
        self.assertNotIn("measurement_summary", response.context)


class SampleTabTest(_Setup):
    """A sample's tab opens a single record, or lists several with figures (#417)."""

    def tab(self, sample: object) -> str:
        return reverse("admin:field_data_sample_grainsize", args=[sample.pk])  # type: ignore[attr-defined]

    def test_one_record_opens_directly(self) -> None:
        sample = self.sample()
        analysis = GrainSize.objects.create(sample=sample, method="L")
        self.client.force_login(self.member)
        response = self.client.get(self.tab(sample))
        self.assertRedirects(
            response,
            reverse(
                "admin:field_data_sample_grainsize_change",
                args=[sample.pk, analysis.pk],
            ),
        )

    def test_several_records_listed_with_figures(self) -> None:
        sample = self.sample()
        for _ in range(2):
            GrainSize.objects.create(
                sample=sample,
                method="L",
                classes=[1.0, 10.0, 100.0],
                measured_data=[1.0, 2.0, 1.0],
            )
        self.client.force_login(self.member)
        response = self.client.get(self.tab(sample))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            list(response.context["cl"].list_display)[-1], "key_figures"
        )
        self.assertContains(response, "Silt [%]")
        self.assertContains(response, "50.0")

    def test_sorting_keeps_the_list(self) -> None:
        sample = self.sample()
        GrainSize.objects.create(sample=sample, method="L")
        self.client.force_login(self.member)
        response = self.client.get(self.tab(sample), {"o": "1"})
        self.assertEqual(response.status_code, 200)

    def test_list_of_all_records_keeps_its_columns(self) -> None:
        self.client.force_login(self.member)
        response = self.client.get(
            reverse("admin:analysis_grainsize_changelist")
        )
        self.assertNotIn("key_figures", response.context["cl"].list_display)


class ReferenceLinkTest(_Setup):
    """The link says it opens a tab (#417)."""

    def test_reference_link_says_it_opens_a_new_tab(self) -> None:
        sample = self.sample()
        self.client.force_login(self.member)
        response = self.client.get(
            reverse("admin:field_data_sample_change", args=[sample.pk])
        )
        self.assertContains(response, "(opens in a new tab)")
