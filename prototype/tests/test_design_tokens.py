"""The design values in the code match design/tokens.json (#451)."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

from django.conf import settings
from django.test import RequestFactory, SimpleTestCase

from prototype.unfold_settings import UNFOLD

_BASE = Path(settings.BASE_DIR)
_TOKENS = _BASE / "design" / "tokens.json"
_TOKENS_CSS = _BASE / "static" / "css" / "tokens.css"
_VARIABLE = re.compile(r"--cgdb-([a-z0-9-]+):\s*([^;]+);")
_OKLCH = re.compile(r"oklch\(\s*([\d.]+)%\s+([\d.]+)\s+([\d.]+)\s*\)")


def _colours() -> dict[str, Any]:
    """Token name to value: a hex string, or one per theme for role tokens."""
    data: dict[str, Any] = json.loads(_TOKENS.read_text("utf-8"))
    return {token["name"]: token["value"] for token in data["color"]["tokens"]}


def _block(selector: str) -> dict[str, str]:
    css = _TOKENS_CSS.read_text("utf-8")
    match = re.search(rf"(?m)^{re.escape(selector)}\s*\{{([^}}]*)\}}", css)
    assert match is not None, f"no {selector} block in tokens.css"
    return dict(_VARIABLE.findall(match.group(1)))


def _srgb(oklch: str) -> tuple[int, int, int]:
    """An oklch() colour as 8-bit sRGB (Björn Ottosson's OKLab matrices)."""
    match = _OKLCH.fullmatch(oklch)
    assert match is not None, oklch
    lightness = float(match.group(1)) / 100
    chroma, hue = float(match.group(2)), math.radians(float(match.group(3)))
    a, b = chroma * math.cos(hue), chroma * math.sin(hue)
    l_ = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m_ = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s_ = (lightness - 0.0894841775 * a - 1.2914855480 * b) ** 3
    linear = (
        4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_,
        -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_,
        -0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_,
    )

    def encode(channel: float) -> int:
        channel = min(max(channel, 0.0), 1.0)
        if channel <= 0.0031308:
            encoded = 12.92 * channel
        else:
            encoded = 1.055 * channel ** (1 / 2.4) - 0.055
        return round(encoded * 255)

    red, green, blue = (encode(channel) for channel in linear)
    return red, green, blue


def _hex(value: str) -> tuple[int, int, int]:
    digits = value.removeprefix("#")
    return int(digits[0:2], 16), int(digits[2:4], 16), int(digits[4:6], 16)


class PaletteTest(SimpleTestCase):
    """The Unfold palettes are the primary and base scales of tokens.json.

    The settings hold oklch() values and tokens.json hex values, so one
    step of rounding per channel is allowed.
    """

    def test_palettes_match(self) -> None:
        colours = _colours()
        for scale in ("primary", "base"):
            for step, value in UNFOLD["COLORS"][scale].items():
                with self.subTest(scale=scale, step=step):
                    expected = _hex(colours[f"{scale}-{step}"])
                    for got, want in zip(_srgb(value), expected, strict=True):
                        self.assertLessEqual(abs(got - want), 1)

    def test_every_step_is_set(self) -> None:
        colours = _colours()
        for scale in ("primary", "base"):
            steps = {
                name.removeprefix(f"{scale}-")
                for name in colours
                if re.fullmatch(rf"{scale}-\d+", name)
            }
            self.assertEqual(set(UNFOLD["COLORS"][scale]), steps)


class TokensCssTest(SimpleTestCase):
    """tokens.css repeats values of tokens.json, never its own."""

    def test_light_values_match(self) -> None:
        colours = _colours()
        for name, value in _block(":root").items():
            with self.subTest(token=name):
                self.assertIn(name, colours)
                self.assertEqual(value.upper(), colours[name]["light"].upper())

    def test_dark_values_match(self) -> None:
        colours = _colours()
        for name, value in _block(".dark").items():
            with self.subTest(token=name):
                self.assertIn(name, colours)
                self.assertEqual(value.upper(), colours[name]["dark"].upper())

    def test_every_token_has_both_themes(self) -> None:
        self.assertEqual(set(_block(":root")), set(_block(".dark")))

    def test_loaded_before_styles(self) -> None:
        request = RequestFactory().get("/")
        styles = [url(request) for url in settings.UNFOLD["STYLES"]]
        self.assertLess(
            styles.index(f"{settings.STATIC_URL}css/tokens.css"),
            styles.index(f"{settings.STATIC_URL}css/styles.css"),
        )
