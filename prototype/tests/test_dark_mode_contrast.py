"""Primary text in dark mode is readable (#339).

static/css/styles.css gives primary-400 and primary-500 lighter values in
dark mode, taken from the palette in prototype/unfold_settings.py. These
tests keep the copied values in step with the palette and check their
contrast against Unfold's dark backgrounds with the WCAG formula.
"""

from __future__ import annotations

import math
import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase
from unfold.settings import CONFIG_DEFAULTS

from prototype.unfold_settings import UNFOLD

_CSS = Path(settings.BASE_DIR) / "static" / "css" / "styles.css"
_OKLCH = re.compile(r"oklch\(\s*([\d.]+)%?\s+([\d.]+)\s+([\d.]+)\s*\)")

# WCAG 2.2, 1.4.3: normal text needs 4.5:1.
_TEXT_CONTRAST = 4.5


def _oklch(value: str) -> tuple[float, float, float]:
    match = _OKLCH.search(value)
    assert match is not None, value
    lightness, chroma, hue = (float(part) for part in match.groups())
    if "%" in value.split()[0]:
        lightness /= 100
    return lightness, chroma, hue


def _luminance(value: str) -> float:
    """Relative luminance of an oklch() colour, clipped to sRGB."""
    lightness, chroma, hue = _oklch(value)
    a = chroma * math.cos(math.radians(hue))
    b = chroma * math.sin(math.radians(hue))
    l_ = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m_ = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s_ = (lightness - 0.0894841775 * a - 1.2914855480 * b) ** 3
    linear = (
        4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_,
        -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_,
        -0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_,
    )
    r, g, b_ = (min(max(channel, 0.0), 1.0) for channel in linear)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b_


def _contrast(first: str, second: str) -> float:
    lighter, darker = sorted(
        (_luminance(first), _luminance(second)), reverse=True
    )
    return (lighter + 0.05) / (darker + 0.05)


def _dark_overrides() -> dict[str, str]:
    block = re.search(r":root\.dark\s*\{([^}]*)\}", _CSS.read_text("utf-8"))
    assert block is not None, "no :root.dark block in styles.css"
    return dict(
        re.findall(r"--color-primary-(\d+):\s*([^;]+);", block.group(1))
    )


def _background(selector: str) -> str:
    """The background colour of the rule for *selector* (a regex)."""
    match = re.search(
        rf"(?m)^{selector}\s*\{{\s*background-color:\s*([^;]+);",
        _CSS.read_text("utf-8"),
    )
    assert match is not None, selector
    return match.group(1)


class DarkModeContrastTest(SimpleTestCase):
    """The dark-mode primary shades are readable and come from the palette."""

    primary = UNFOLD["COLORS"]["primary"]
    base = {**CONFIG_DEFAULTS["COLORS"]["base"], **UNFOLD["COLORS"].get("base", {})}

    def test_overrides_reuse_lighter_palette_shades(self) -> None:
        overrides = _dark_overrides()
        self.assertEqual(_oklch(overrides["500"]), _oklch(self.primary["300"]))
        self.assertEqual(_oklch(overrides["400"]), _oklch(self.primary["200"]))

    def test_text_is_readable_on_dark_backgrounds(self) -> None:
        for weight, colour in _dark_overrides().items():
            for background in ("900", "800"):
                with self.subTest(primary=weight, base=background):
                    self.assertGreaterEqual(
                        _contrast(colour, self.base[background]),
                        _TEXT_CONTRAST,
                    )

    def test_palette_500_alone_was_too_dark(self) -> None:
        """The reason for the overrides; drop them if this stops holding."""
        self.assertLess(
            _contrast(self.primary["500"], self.base["900"]), _TEXT_CONTRAST
        )

    def test_action_bar_keeps_white_text_readable(self) -> None:
        """White on primary-500 is too weak since #451; the bar takes 600."""
        colour = _background(r"\.dark \.bg-primary-600\.dark\\:bg-primary-500")
        self.assertEqual(_oklch(colour), _oklch(self.primary["600"]))
        self.assertGreaterEqual(
            _contrast(colour, "oklch(100% 0 0)"), _TEXT_CONTRAST
        )

    def test_surfaces_keep_the_palette_500(self) -> None:
        """Share bar segments with dark:bg-primary-500 do not take the
        lighter text value, which would match the previous segment (#451)."""
        colour = _background(r"\.dark \.dark\\:bg-primary-500")
        self.assertEqual(_oklch(colour), _oklch(self.primary["500"]))
        self.assertNotEqual(_oklch(colour), _oklch(_dark_overrides()["500"]))
