"""The design-tokens directive renders design/tokens.json (#455)."""

from __future__ import annotations

import io
import json
import tempfile
from pathlib import Path
from typing import Any

from django.conf import settings
from django.test import SimpleTestCase
from sphinx.application import Sphinx
from sphinx.util.docutils import docutils_namespace

_EXT = Path(settings.BASE_DIR) / "docs" / "source" / "_ext"
_TOKENS = Path(settings.BASE_DIR) / "design" / "tokens.json"


def _build(page: str) -> tuple[str, str]:
    """Build one Markdown page with the directive; return HTML and warnings."""
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "src"
        src.mkdir()
        (src / "conf.py").write_text(
            "import sys\n"
            f"sys.path.insert(0, {str(_EXT)!r})\n"
            'extensions = ["myst_parser", "design_tokens"]\n'
            'source_suffix = {".md": "markdown"}\n',
            encoding="utf-8",
        )
        (src / "index.md").write_text(page, encoding="utf-8")
        warnings = io.StringIO()
        # Without it a second build in one process re-registers Sphinx's
        # own directives and nodes and warns about each.
        with docutils_namespace():
            app = Sphinx(
                str(src),
                str(src),
                str(Path(tmp) / "out"),
                str(Path(tmp) / "doctrees"),
                "html",
                status=None,
                warning=warnings,
                freshenv=True,
            )
            app.build()
        html = (Path(tmp) / "out" / "index.html").read_text(encoding="utf-8")
    return html, warnings.getvalue()


def _colour(name: str) -> dict[str, Any]:
    with _TOKENS.open(encoding="utf-8") as file:
        tokens = json.load(file)["color"]["tokens"]
    return next(token for token in tokens if token["name"] == name)


class ColourTableTest(SimpleTestCase):
    def test_shows_both_values_and_the_usage(self) -> None:
        html, warnings = _build("# T\n\n```{design-tokens} color\n:names: ink\n```\n")

        ink = _colour("ink")
        self.assertEqual(warnings, "")
        self.assertIn(ink["value"]["light"], html)
        self.assertIn(ink["value"]["dark"], html)
        self.assertIn(ink["usage"], html)

    def test_unknown_token_fails(self) -> None:
        _, warnings = _build("# T\n\n```{design-tokens} color\n:names: nonsense\n```\n")

        self.assertIn("nonsense", warnings)


class ReleaseTableTest(SimpleTestCase):
    def test_names_each_release(self) -> None:
        html, warnings = _build("# T\n\n```{design-tokens} release\n```\n")

        self.assertEqual(warnings, "")
        self.assertIn("CGDB 2 Arica", html)
        self.assertIn(_colour("rel-arica-deep")["value"]["dark"], html)


class ContrastTableTest(SimpleTestCase):
    def test_computes_both_themes(self) -> None:
        html, warnings = _build(
            "# T\n\n```{design-tokens} contrast\nline-strong surface 3\n```\n"
        )

        self.assertEqual(warnings, "")
        # The values design/tokens.json gives, measured in the review.
        self.assertIn("3.30", html)
        self.assertIn("4.25", html)

    def test_pair_below_its_need_fails(self) -> None:
        # line on surface is decoration only and stays far below 3:1.
        _, warnings = _build(
            "# T\n\n```{design-tokens} contrast\nline surface 3\n```\n"
        )

        self.assertIn("line on surface is below 3:1", warnings)
