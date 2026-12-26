"""The design values in the code match design/tokens.json (#451).

Colours, palettes, font files and font stacks are repeated by hand in
static/css and prototype/unfold_settings.py; these tests catch a value
that was changed in one place only.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

from django.conf import settings
from django.test import RequestFactory, SimpleTestCase

from prototype.dashboard import SEGMENT_COLOURS
from prototype.unfold_settings import UNFOLD

_BASE = Path(settings.BASE_DIR)
_TOKENS = _BASE / "design" / "tokens.json"
_TOKENS_CSS = _BASE / "static" / "css" / "tokens.css"
_FONTS_CSS = _BASE / "static" / "css" / "fonts.css"
_STYLES_CSS = _BASE / "static" / "css" / "styles.css"
_VARIABLE = re.compile(r"--cgdb-([a-z0-9-]+):\s*([^;]+);")
_OKLCH = re.compile(r"oklch\(\s*([\d.]+)%\s+([\d.]+)\s+([\d.]+)\s*\)")


def _tokens() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(_TOKENS.read_text("utf-8"))
    return data


def _colours() -> dict[str, Any]:
    """Token name to value: a hex string, or one per theme for role tokens."""
    return {token["name"]: token["value"] for token in _tokens()["color"]["tokens"]}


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
        for name in ("fonts", "tokens"):
            with self.subTest(stylesheet=name):
                self.assertLess(
                    styles.index(f"{settings.STATIC_URL}css/{name}.css"),
                    styles.index(f"{settings.STATIC_URL}css/styles.css"),
                )


class FontsTest(SimpleTestCase):
    """fonts.css loads the font files of tokens.json, styles.css its stacks."""

    def test_font_faces_are_the_token_fonts(self) -> None:
        faces = {
            (family, weight, path.removeprefix("../"))
            for family, weight, path in re.findall(
                r'font-family:\s*"([^"]+)";[^}]*?font-weight:\s*(\d+);'
                r'[^}]*?url\("([^"]+)"\)',
                _FONTS_CSS.read_text("utf-8"),
            )
        }
        fonts = {
            (font["family"], font["weight"], font["file"])
            for font in _tokens()["type"]["fonts"]
        }
        self.assertEqual(faces, fonts)

    def test_font_files_exist(self) -> None:
        for font in _tokens()["type"]["fonts"]:
            with self.subTest(file=font["file"]):
                self.assertTrue((_BASE / "static" / font["file"]).is_file())

    def test_stacks_match(self) -> None:
        css = _STYLES_CSS.read_text("utf-8")
        for name, stack in _tokens()["type"]["families"].items():
            with self.subTest(family=name):
                match = re.search(rf"--font-{name}:\s*([^;]+);", css)
                assert match is not None, name
                self.assertEqual(match.group(1), stack)


class SegmentColoursTest(SimpleTestCase):
    """The share bars of the start page use the stage tokens (#477)."""

    def test_segments_are_the_stage_tokens(self) -> None:
        colours = _colours()
        stages = ("stage-1", "stage-2", "stage-3", "stage-rest")
        self.assertEqual(len(SEGMENT_COLOURS), len(stages))
        for stage, classes in zip(stages, SEGMENT_COLOURS, strict=True):
            light, dark = classes.split()
            with self.subTest(stage=stage):
                self.assertEqual(
                    colours[light.removeprefix("bg-")], colours[stage]["light"]
                )
                self.assertEqual(
                    colours[dark.removeprefix("dark:bg-")], colours[stage]["dark"]
                )
