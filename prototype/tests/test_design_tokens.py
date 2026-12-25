"""The design values in the code match design/tokens.json (#451)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from django.conf import settings
from django.test import RequestFactory, SimpleTestCase

_BASE = Path(settings.BASE_DIR)
_TOKENS = _BASE / "design" / "tokens.json"
_TOKENS_CSS = _BASE / "static" / "css" / "tokens.css"
_VARIABLE = re.compile(r"--cgdb-([a-z0-9-]+):\s*([^;]+);")


def _colours() -> dict[str, dict[str, str]]:
    data: dict[str, Any] = json.loads(_TOKENS.read_text("utf-8"))
    return {token["name"]: token["value"] for token in data["color"]["tokens"]}


def _block(selector: str) -> dict[str, str]:
    css = _TOKENS_CSS.read_text("utf-8")
    match = re.search(rf"(?m)^{re.escape(selector)}\s*\{{([^}}]*)\}}", css)
    assert match is not None, f"no {selector} block in tokens.css"
    return dict(_VARIABLE.findall(match.group(1)))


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
