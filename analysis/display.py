"""How measurement results are shown on their pages and in the lists (#409).

Numbers go through Django's number formatting. Stored values keep their full
precision; only the display is rounded, to the places set below.
"""

from __future__ import annotations

import math
from decimal import ROUND_HALF_UP, Decimal
from itertools import pairwise
from typing import TYPE_CHECKING, NamedTuple

from django.template.loader import render_to_string
from django.utils.formats import number_format

if TYPE_CHECKING:
    from collections.abc import Sequence

    from django.utils.safestring import SafeString

    from .models import GrainSize

# Decimal places shown, chosen with the users (#409): shares in percent to
# 0.1, ages in ka to 1 a. Other values are shown as stored.
PERCENT_PLACES = 1
AGE_PLACES = 3

# Grain size fractions of DIN EN ISO 14688-1, coarsest bound in µm; the
# names and bounds are those of GrainSize._reclassify().
FRACTIONS: tuple[tuple[str, str], ...] = (
    ("clay", "Clay < 2 µm"),
    ("fine_silt", "Fine silt 2–6.3 µm"),
    ("medium_silt", "Medium silt 6.3–20 µm"),
    ("coarse_silt", "Coarse silt 20–63 µm"),
    ("fine_sand", "Fine sand 63–200 µm"),
    ("medium_sand", "Medium sand 200–630 µm"),
    ("coarse_sand", "Coarse sand 630–2000 µm"),
    ("gravel", "Gravel ≥ 2000 µm"),
)
_ISO_BOUNDS_UM = (2, 6.3, 20, 63, 200, 630, 2000)


class Figure(NamedTuple):
    """One key figure of a result: its label, the text of its value, a unit."""

    label: str
    value: str
    unit: str = ""


class Bar(NamedTuple):
    """One row of a bar list: a name, the bar's width in percent, its figure."""

    label: str
    width: float
    value: str


def format_number(
    value: float | Decimal | None, places: int | None = None
) -> str:
    """The value in the site's number format, or "—" when it is missing.

    With *places*, rounded half up to that many places; without, a Decimal
    keeps its stored places and a float its digits.
    """
    if value is None:
        return "—"
    if places is None:
        return number_format(value)
    # number_format cuts digits off; round half up first.
    rounded = Decimal(str(value)).quantize(
        Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP
    )
    return number_format(rounded, decimal_pos=places)


def format_with_error(
    value: float | Decimal | None,
    error: float | Decimal | None,
    places: int | None = None,
) -> str:
    """The value with "± error", the value alone, or "—" without a value."""
    if value is None:
        return "—"
    if error is None:
        return format_number(value, places)
    return f"{format_number(value, places)} ± {format_number(error, places)}"


def fraction_bars(analysis: GrainSize) -> list[Bar]:
    """The eight fractions from clay to gravel, as shares of the distribution."""
    return [
        Bar(
            label,
            max(0.0, min(100.0, share)) if share is not None else 0.0,
            f"{format_number(share, PERCENT_PLACES)} %"
            if share is not None
            else "—",
        )
        for field, label in FRACTIONS
        for share in [getattr(analysis, field)]
    ]


def texture_figures(analysis: GrainSize) -> list[Figure]:
    """Clay, silt, sand and gravel: the sums of their fractions."""
    groups = (
        ("Clay", ("clay",)),
        ("Silt", ("fine_silt", "medium_silt", "coarse_silt")),
        ("Sand", ("fine_sand", "medium_sand", "coarse_sand")),
        ("Gravel", ("gravel",)),
    )
    figures = []
    for label, fields in groups:
        shares = [getattr(analysis, field) for field in fields]
        total = None if None in shares else sum(shares)
        figures.append(
            Figure(label, format_number(total, PERCENT_PLACES), "%")
        )
    return figures


# Rows of the statistics table: the label, then the field of the standard
# statistic and of the Folk & Ward one, as the instrument file names them
# (av_parser.STATS_KEY_MAP); Folk & Ward has no mode.
_STATISTICS = (
    ("Mean", "mean", "fwmean"),
    ("Median", "median", "fwmedian"),
    ("Mode", "mode", None),
    ("Standard deviation", "std", "fwsd"),
    ("Skewness", "skew", "fwskew"),
    ("Kurtosis", "kurtosis", "fwkurt"),
)


def statistics_rows(analysis: GrainSize) -> list[tuple[str, str, str]]:
    """Each statistic as stored, standard and Folk & Ward side by side.

    Empty when no statistic is stored.
    """
    rows = [
        (
            label,
            format_number(getattr(analysis, standard)),
            format_number(getattr(analysis, folk_ward)) if folk_ward else "—",
        )
        for label, standard, folk_ward in _STATISTICS
    ]
    if all(standard == folk_ward == "—" for _, standard, folk_ward in rows):
        return []
    return rows


def count_bars(counts: Sequence[tuple[str, int]]) -> list[Bar]:
    """Counts per name, largest first, each bar against the largest count."""
    ordered = sorted(counts, key=lambda item: (-item[1], item[0]))
    largest = max((number for _, number in ordered), default=0)
    return [
        Bar(
            name,
            number / largest * 100 if largest else 0.0,
            format_number(number),
        )
        for name, number in ordered
    ]


# Plot area of the distribution chart, in SVG user units.
_WIDTH, _HEIGHT = 720, 240
_LEFT, _RIGHT, _TOP, _BOTTOM = 48, 12, 12, 36
_PLOT_WIDTH = _WIDTH - _LEFT - _RIGHT
_PLOT_HEIGHT = _HEIGHT - _TOP - _BOTTOM


class _LogAxis(NamedTuple):
    """Grain size in µm to x on a log scale between the smallest and largest bin."""

    low: float
    high: float

    def x(self, diameter: float) -> float:
        span = self.high - self.low or 1.0
        return _LEFT + (math.log10(diameter) - self.low) / span * _PLOT_WIDTH

    def covers(self, diameter: float) -> bool:
        return 10**self.low <= diameter <= 10**self.high


def _shares(
    classes: Sequence[float], measured: Sequence[float]
) -> list[tuple[float, float]]:
    """Each bin's diameter and its share of the sum of all bins in percent."""
    total = sum(measured)
    return [
        (diameter, amount / total * 100)
        for diameter, amount in zip(classes, measured, strict=True)
        if diameter > 0
    ]


def _hover_bins(
    xs: list[float], points: list[tuple[float, float]]
) -> list[dict[str, str]]:
    """One target per bin, reaching halfway to its neighbours."""
    edges = [_LEFT, *((a + b) / 2 for a, b in pairwise(xs)), _WIDTH - _RIGHT]
    return [
        {
            "x": f"{start:.1f}",
            "width": f"{end - start:.1f}",
            "title": f"{format_number(diameter)} µm: {format_number(share, 2)} %",
        }
        for (start, end), (diameter, share) in zip(
            pairwise(edges), points, strict=True
        )
    ]


def distribution_svg(
    classes: Sequence[float], measured: Sequence[float]
) -> SafeString:
    """The grain size distribution as an inline SVG line on a log axis.

    The y value of a bin is its share of the sum of all bins in percent,
    the scale the fractions are computed on. Each bin has a hover target
    with its diameter and share; the ISO 14688-1 bounds are drawn as lines.
    """
    points = _shares(classes, measured)
    diameters = [diameter for diameter, _ in points]
    axis = _LogAxis(math.log10(min(diameters)), math.log10(max(diameters)))
    top_share = max(share for _, share in points) or 1.0
    xs = [axis.x(diameter) for diameter in diameters]
    ys = [_TOP + _PLOT_HEIGHT * (1 - share / top_share) for _, share in points]
    return render_to_string(
        "admin/analysis/grain_size_distribution.html",
        {
            "width": _WIDTH,
            "height": _HEIGHT,
            "left": _LEFT,
            "plot_right": _WIDTH - _RIGHT,
            "baseline": _TOP + _PLOT_HEIGHT,
            "top": _TOP,
            "plot_height": _PLOT_HEIGHT,
            "line": " ".join(
                f"{cx:.1f},{cy:.1f}" for cx, cy in zip(xs, ys, strict=True)
            ),
            "y_max": format_number(top_share, PERCENT_PLACES),
            "bounds": [
                {"x": f"{axis.x(bound):.1f}", "label": format_number(bound)}
                for bound in _ISO_BOUNDS_UM
                if axis.covers(bound)
            ],
            "bins": _hover_bins(xs, points),
        },
    )
