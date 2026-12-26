# Brand

## The mark

The mark is called **the fault**: three layers like a database stack, offset along a fault. It stands for stratigraphy and data storage at once.

| Property | Value |
|---|---|
| Grid | 64 × 64 units |
| Layers | three, each 12 units high, 4 units apart |
| Fault | dips 14° from the vertical |
| Right block | lowered by 7 units |
| Gap along the fault | 3.2 units |
| Small version | two layers, for sizes below 24 px; not drawn yet |

Colours, top to bottom:

| Layer | On light | On dark |
|---|---|---|
| Top left | `#3D98B4` | `#7CCBE0` |
| Top right (raised block) | `core` `#E8553A` | `#F0674D` |
| Middle | `primary` `#0A6C8C` | `#3E9DB9` |
| Bottom | `ink` `#0E1B24` | `#FFFFFF` |

The top-left blue is a logo colour only and not a token: 3.31:1 on white, 3.05:1 on `ground`.

The files are in `static/assets/`: `cgdb-mark.svg` for light grounds, `cgdb-mark-on-dark.svg` for dark ones.

## Wordmark and lockups

- “CGDB” in IBM Plex Sans 600, letter spacing +0.01em, always capitals.
- The full name “Cologne Geomorphological Database System” below it in IBM Plex Mono 500, capitals, letter spacing +0.08em.
- In all logo and banner files the type is converted to outlines.

| Lockup | Use |
|---|---|
| Horizontal, without name line | Default in the interface and beside other logos |
| Horizontal, with name line | First contact: documentation, posters, slides |
| Stacked | Square areas |
| Mark alone | Where “CGDB” already stands beside it as text |
| Single colour, `ink` or white | Stamps, engraving, one-colour print, busy backgrounds |

## App icon and favicon

The mark on a dark tile in `ink`, corner radius 22 % of the edge (`radius-lg` at 64 px). On iOS without rounding and without margin. `favicon.svg` is the dark tile and serves both themes.

## Clear space and minimum size

- Clear space: one layer height (12 units of the grid) on every side.
- Minimum: mark 24 px; lockup without name line 20 px high; with name line 48 px high.

## Misuse

The mark must not be recoloured, rotated, mirrored, given shadows or gradients, or split into single layers. It must not be set on a background where the bottom layer has less than 3:1.

## Beside other marks

- **Order:** the institution responsible for the document comes first. CGDB stands last in the row, as a tool, not as the sender.
- **Size:** all marks in a row have the same optical height. CGDB is never larger than the institution's mark.
- **Distance:** at least twice the layer height between two marks; no dividing lines, no shared panel.
- **Version:** the horizontal lockup without name line; on coloured or busy grounds the single-colour version.
- **No mixing:** the mark is not interlocked with another, and colours of other brands do not enter CGDB surfaces.
- **OpenGeomorph:** a separate identity. Side by side, the same rules apply as for any other brand.

The partner's rules take precedence. The rules of the University of Cologne and of CGSL (clear space, minimum size, permitted colour versions, order of funder logos) are not recorded yet ([#457](https://github.com/Cologne-Geomorphological-Software-Lab/CGDB/issues/457)).

## Licences

- Software: MIT.
- IBM Plex: SIL Open Font License 1.1. Material Symbols: Apache License 2.0. Both may be redistributed with CGDB together with their licence texts.
- The logo is not covered by the MIT License. It is reserved for the project: it may be used to refer to CGDB, and installations may show it unchanged.
- The licence of the login illustrations is not decided yet ([#457](https://github.com/Cologne-Geomorphological-Software-Lab/CGDB/issues/457)).
- Derived installations may show logo and login artwork unchanged. Their own mark stands beside CGDB's as described above, not in its place.
