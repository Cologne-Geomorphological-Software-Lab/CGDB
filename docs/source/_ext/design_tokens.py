"""The ``design-tokens`` directive: tables from design/tokens.json (#455).

The design pages take colours, sizes and type styles from the file that
holds them, so the documentation shows the values the code uses. The first
argument names the kind of table:

- ``color`` with ``:names:``: tokens with their light and dark value.
- ``scale`` with ``:names:``: the steps of a palette such as ``primary``.
- ``release``: the five colours of each release palette, day and night.
- ``contrast``: one pair per content line, ``foreground background needs``.
  The build fails if a pair is below what it needs in either theme.
- ``type``, ``fonts``, ``spacing``, ``radius``, ``shadow``, ``size``.
"""

from __future__ import annotations

import json
import re
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

from docutils import nodes
from docutils.parsers.rst import directives
from sphinx.util.docutils import SphinxDirective

if TYPE_CHECKING:
    from collections.abc import Callable

    from sphinx.application import Sphinx

TOKENS = Path(__file__).resolve().parents[3] / "design" / "tokens.json"

_HEX = re.compile(r"#[0-9A-Fa-f]{6}")
_SWATCH = (
    '<span style="display:inline-block;width:1.1em;height:1.1em;'
    "margin-right:0.4em;vertical-align:middle;border:1px solid #7F909B;"
    'border-radius:3px;background:{}"></span>'
)
_RELEASE_ROLES = ("sky", "light", "rock", "sea", "deep")
# sRGB transfer function, as in WCAG 2.
_LINEAR_LIMIT = 0.04045
_LINEAR_SLOPE = 12.92

Cell = str | nodes.Node | list[nodes.Node]


@cache
def _tokens() -> dict[str, Any]:
    with TOKENS.open(encoding="utf-8") as file:
        tokens: dict[str, Any] = json.load(file)
    return tokens


def _colours() -> dict[str, Any]:
    """Token name to value: a hex string, or one per theme."""
    return {token["name"]: token for token in _tokens()["color"]["tokens"]}


def _themes(value: str | dict[str, str]) -> tuple[str, str]:
    """The light and the dark value; palette steps have one for both."""
    if isinstance(value, str):
        return value, value
    return value["light"], value["dark"]


def contrast(first: str, second: str) -> float:
    """WCAG 2 contrast ratio of two hex colours."""

    def luminance(colour: str) -> float:
        channels = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        linear = [
            c / _LINEAR_SLOPE
            if c <= _LINEAR_LIMIT
            else ((c + 0.055) / 1.055) ** 2.4
            for c in channels
        ]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    lighter, darker = sorted(
        (luminance(first), luminance(second)), reverse=True
    )
    return (lighter + 0.05) / (darker + 0.05)


def _swatch(colour: str) -> list[nodes.Node]:
    # Only a checked hex value reaches the raw HTML.
    if not _HEX.fullmatch(colour):
        msg = f"not a hex colour: {colour!r}"
        raise ValueError(msg)
    return [
        nodes.raw("", _SWATCH.format(colour), format="html"),
        nodes.literal(text=colour),
    ]


def _row(cells: tuple[Cell, ...]) -> nodes.row:
    row = nodes.row()
    for cell in cells:
        entry = nodes.entry()
        paragraph = nodes.paragraph()
        if isinstance(cell, str):
            paragraph += nodes.Text(cell)
        elif isinstance(cell, list):
            paragraph.extend(cell)
        else:
            paragraph += cell
        entry += paragraph
        row += entry
    return row


def _table(head: tuple[str, ...], rows: list[tuple[Cell, ...]]) -> nodes.table:
    table = nodes.table()
    group = nodes.tgroup(cols=len(head))
    table += group
    for _ in head:
        group += nodes.colspec(colwidth=1)
    thead = nodes.thead()
    thead += _row(head)
    group += thead
    body = nodes.tbody()
    for cells in rows:
        body += _row(cells)
    group += body
    return table


def _release_name(slug: str) -> str:
    """'CGDB 2 Arica' from the usage note of the release's sky colour."""
    usage = _colours()[f"rel-{slug}-sky"]["usage"]
    match = re.match(r"Release palette (CGDB \d+ [^:]+):", usage)
    if match is None:
        msg = f"rel-{slug}-sky does not name its release"
        raise ValueError(msg)
    return match.group(1)


class DesignTokensDirective(SphinxDirective):
    """Render one kind of design token as a table."""

    required_arguments = 1
    has_content = True
    option_spec = {"names": directives.unchanged_required}

    def run(self) -> list[nodes.Node]:
        """Build the table of the kind given as the argument."""
        self.env.note_dependency(str(TOKENS))
        builders: dict[str, Callable[[], nodes.table]] = {
            "color": self._color,
            "scale": self._scale,
            "release": self._release,
            "contrast": self._contrast,
            "type": self._type,
            "fonts": self._fonts,
            "spacing": self._plain,
            "radius": self._plain,
            "shadow": self._plain,
            "size": self._plain,
        }
        kind = self.arguments[0]
        if kind not in builders:
            msg = f"design-tokens: unknown kind {kind!r}"
            raise self.error(msg)
        try:
            return [builders[kind]()]
        except (KeyError, ValueError) as error:
            msg = f"design-tokens {kind}: {error}"
            raise self.error(msg) from error

    def _names(self) -> list[str]:
        if "names" not in self.options:
            msg = f"design-tokens {self.arguments[0]} needs :names:"
            raise self.error(msg)
        return str(self.options["names"]).split()

    def _color(self) -> nodes.table:
        colours = _colours()
        rows: list[tuple[Cell, ...]] = []
        for name in self._names():
            light, dark = _themes(colours[name]["value"])
            rows.append(
                (
                    nodes.literal(text=name),
                    _swatch(light),
                    _swatch(dark),
                    colours[name]["usage"],
                )
            )
        return _table(("Token", "Light", "Dark", "Use"), rows)

    def _scale(self) -> nodes.table:
        colours = _colours()
        rows: list[tuple[Cell, ...]] = []
        for prefix in self._names():
            steps = [
                name
                for name in colours
                if re.fullmatch(rf"{re.escape(prefix)}-\d+", name)
            ]
            if not steps:
                msg = f"no palette {prefix!r}"
                raise ValueError(msg)
            rows.extend(
                (nodes.literal(text=name), _swatch(colours[name]["value"]))
                for name in steps
            )
        return _table(("Step", "Value"), rows)

    def _release(self) -> nodes.table:
        colours = _colours()
        slugs = list(
            dict.fromkeys(
                match.group(1)
                for name in colours
                if (match := re.fullmatch(r"rel-(.+)-sky", name))
            )
        )
        rows: list[tuple[Cell, ...]] = []
        for slug in slugs:
            for index, theme in enumerate(("day", "night")):
                cells: list[Cell] = [_release_name(slug), theme]
                cells.extend(
                    _swatch(
                        _themes(colours[f"rel-{slug}-{role}"]["value"])[index]
                    )
                    for role in _RELEASE_ROLES
                )
                rows.append(tuple(cells))
        return _table(("Release", "Theme", *_RELEASE_ROLES), rows)

    def _contrast(self) -> nodes.table:
        colours = _colours()
        rows: list[tuple[Cell, ...]] = []
        for line in self.content:
            if not line.strip():
                continue
            foreground, background, needs = line.split()
            fg_light, fg_dark = _themes(colours[foreground]["value"])
            bg_light, bg_dark = _themes(colours[background]["value"])
            ratios = (contrast(fg_light, bg_light), contrast(fg_dark, bg_dark))
            if min(ratios) < float(needs):
                msg = (
                    f"{foreground} on {background} is below {needs}:1:"
                    f" {ratios[0]:.2f} light, {ratios[1]:.2f} dark"
                )
                raise self.error(msg)
            rows.append(
                (
                    nodes.literal(text=foreground),
                    nodes.literal(text=background),
                    f"{needs}:1",
                    f"{ratios[0]:.2f}",
                    f"{ratios[1]:.2f}",
                )
            )
        return _table(
            ("Foreground", "Background", "Needs", "Light", "Dark"), rows
        )

    def _type(self) -> nodes.table:
        rows: list[tuple[Cell, ...]] = [
            (
                nodes.literal(text=style["name"]),
                group["family"],
                style["fontSize"],
                str(style["fontWeight"]),
                str(style["lineHeight"]),
                style.get("letterSpacing", "0"),
                style["usage"],
            )
            for group in _tokens()["type"]["groups"]
            for style in group["styles"]
        ]
        return _table(
            (
                "Style",
                "Family",
                "Size",
                "Weight",
                "Line height",
                "Letter spacing",
                "Use",
            ),
            rows,
        )

    def _fonts(self) -> nodes.table:
        rows: list[tuple[Cell, ...]] = [
            (name, nodes.literal(text=stack))
            for name, stack in _tokens()["type"]["families"].items()
        ]
        return _table(("Family", "Stack"), rows)

    def _plain(self) -> nodes.table:
        rows: list[tuple[Cell, ...]] = [
            (nodes.literal(text=token["name"]), token["value"], token["usage"])
            for token in _tokens()[self.arguments[0]]["tokens"]
        ]
        return _table(("Token", "Value", "Use"), rows)


def setup(app: Sphinx) -> dict[str, bool]:
    """Register the directive."""
    app.add_directive("design-tokens", DesignTokensDirective)
    return {"parallel_read_safe": True}
