# Foundations

## Colour

Every colour has a light and a dark value. A component names a token, never a hex value; the hex values below are for reference and for checking.

### Surfaces and lines

```{design-tokens} color
:names: ground surface surface-sunken line line-strong
```

`line` is decoration only and never the only edge of a control; inputs, selects, checkboxes and secondary buttons take `line-strong`.

### Text

```{design-tokens} color
:names: ink ink-muted
```

### Action

```{design-tokens} color
:names: primary primary-strong on-primary primary-tint
```

### Accent

```{design-tokens} color
:names: core core-text core-tint core-chip-text
```

`core` must not be used for warnings, errors, counts, links or navigation. If two things in a view would carry it, one of them is wrong.

### Status

```{design-tokens} color
:names: danger-text danger-tint danger warning-text warning-tint success-text success-tint
```

A status is always given by a word or an icon as well; colour alone must not carry it. There is one text tone and one tint per status. `danger` as a border or fill is reserved for the field with an error and the destructive button.

### Dark sidebar

These tokens belong to variant B of the [sidebar](components.md#sidebar-navigation), which is meant for an interface of CGDB's own. The login page uses `sidebar` and `on-sidebar-strong` as well.

```{design-tokens} color
:names: sidebar sidebar-active on-sidebar on-sidebar-strong on-sidebar-muted
```

### Scales

For frameworks that want an eleven-step scale, as Unfold does. `primary` is step 600, `ink` is `base-900`, `ground` is `base-50`, `line` is `base-200`, `line-strong` is `base-400`, `ink-muted` is `base-600`.

```{design-tokens} scale
:names: primary base
```

### Measured contrast

Computed with the WCAG 2 formula from the token values when the documentation is built; the build fails if a pair falls below what it needs. Text needs 4.5:1, the edge of a control and a graphic mark 3:1.

```{design-tokens} contrast
ink ground 4.5
ink surface 4.5
ink surface-sunken 4.5
ink-muted ground 4.5
ink-muted surface 4.5
ink-muted surface-sunken 4.5
primary surface 4.5
primary ground 4.5
on-primary primary 4.5
primary-strong primary-tint 4.5
danger-text surface 4.5
danger-text danger-tint 4.5
warning-text surface 4.5
warning-text warning-tint 4.5
success-text surface 4.5
success-text success-tint 4.5
core-text surface 4.5
core-chip-text core-tint 4.5
on-sidebar sidebar 4.5
on-sidebar-muted sidebar 4.5
on-sidebar-strong sidebar-active 4.5
line-strong surface 3
danger surface 3
core surface 3
primary primary-tint 3
```

### Dark theme

The dark theme is selected, not inverted: every token has its own dark value, measured against the dark surfaces.

- Surfaces get darker towards the back: `surface-sunken`, `ground`, `surface`.
- `primary` becomes lighter and carries dark text (`on-primary`).
- The stage series runs the other way: the furthest stage is the lightest.
- Category colours have their own dark steps of the same hues.
- Tints become dark and saturated; their text tones become light.
- The logo uses its dark-ground version; the login page shows the night version of its illustration.
- The theme follows the user's choice in the interface, not only the system setting.

## Typography

**IBM Plex Sans** for everything that is read, **IBM Plex Mono** for data and capital lines. Weights: Sans 400, 500, 600; Mono 400, 500. No italics, no other weights.

```{design-tokens} fonts
```

Inter, which Unfold ships, stands in for characters that IBM Plex lacks.

```{design-tokens} type
```

Further fixed sizes inside components, not separate styles: button 14.5 px at 600; navigation item 14.5 px; table cell 14 px; table head 13 px at 600; chip 12.5 px at 500; tab 15 px at 500, active 600.

Rules:

- Sentence case everywhere except `eyebrow`, which is always capitals.
- Numbers in tables and tiles use `font-variant-numeric: tabular-nums`.
- Identifiers, coordinates, dates and version numbers are set in `data`.
- Text is left-aligned; numbers in columns are right-aligned. No justified or centred running text.
- Lines of running text should stay below 75 characters.
- The `display` size on the login page scales with the width, `clamp(48px, 6.2vw, 88px)`, and is 40 px on a phone.

## Space

A 4 px series. No other distances.

```{design-tokens} spacing
```

## Radius

```{design-tokens} radius
```

Chips use 5 px, checkboxes 4 px. Progress bars and legend dots are fully round or 2 px; nothing else is pill-shaped.

## Elevation

Cards lie flat on `ground` with a 1 px `line` border and no shadow. There is one shadow, and it is reserved for surfaces that float over the map: layer panel, tool bar, popup.

```{design-tokens} shadow
```

## Control sizes

```{design-tokens} size
```

A pointer target must be at least 40 × 40 px, on touch widths 44 × 44 px.

## Icons

Material Symbols Outlined, weight 400, at `icon` size (20 px); 16 px inside a checkbox, 14 px inside a tab counter, 40 px in an empty state. An icon takes the colour of its text, or `ink-muted` beside `ink` text.

An icon never stands alone for a meaning: either a word stands beside it, or the control has an accessible name (`aria-label`). Decorative icons are hidden from assistive technology (`aria-hidden="true"`).

| Icon | Meaning |
|---|---|
| `error` | Error |
| `warning` | Warning |
| `check_circle` | Success |
| `info` | Information |
| `arrow_drop_down` | Select |
| `chevron_right` | Collapsed group |
| `arrow_forward` | Row that opens something |
| `lock` | No access |
| `check` | Checked box |
