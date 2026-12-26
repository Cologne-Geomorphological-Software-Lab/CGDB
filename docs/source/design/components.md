# Layout and components

## Frame

A page has a sidebar on the left and the content on the right, on `ground`.

| Part | Value |
|---|---|
| Sidebar width | 248 px |
| Content padding | 26 px top, `space-8` (32 px) sides, 36 px bottom |
| Distance between blocks | 22 px; between cards in a grid `space-6` (24 px) or `space-5` (20 px) |
| Content width | fills the space; running text limited by line length |

## Page header

Top of the content, on `ground`, without a panel of its own:

1. Breadcrumb in `eyebrow` style, `ink-muted` (for example `FIELD DATA / SAMPLES`).
2. Page title in `h1`, 4 px below.
3. Actions to the right of the title, baseline-aligned, 10 px apart, the primary action furthest right. They wrap below the title when the width is short.

## Widths

| Width | Behaviour |
|---|---|
| from 1280 px | Sidebar visible; grids of up to four columns |
| 768 to 1279 px | Sidebar behind a menu button; grids of two columns |
| below 768 px | One column; tables scroll sideways inside their card or turn into a card list; buttons share the width and are `control-h-lg` high |

Nothing may be cut off or make the page itself scroll sideways at 390 px.

## States of all controls

| State | Rule |
|---|---|
| Default | As specified per component. |
| Hover | Filled `primary` → `primary-strong`. Controls on `surface` → background `surface-sunken`. Links → `primary-strong`, underlined. Rows and navigation items → `surface-sunken` (active items keep `primary-tint`). |
| Focus | `outline: 2px solid` `primary`, `outline-offset: 2px`, on `:focus-visible`. Never removed, never replaced by a colour change alone. |
| Pressed | Same as hover. No movement, no shadow. |
| Selected, active | Background `primary-tint`, text `primary-strong`, weight 600; or filled `primary` with `on-primary` for a toggled tool. |
| Disabled | Background `surface-sunken`, text `ink-muted`, no hover. The control stays in place and is not hidden. If it is not obvious why, the reason stands beside it. |
| Error | Border `danger`, message below in `danger-text` with the icon `error`. |
| Loading | The control keeps its size; its label stays. The indicator is not specified yet. |

Transitions, where used, last at most 150 ms and change only colour. With `prefers-reduced-motion: reduce` there are none.

## Button

Triggers an action.

| Measure | Value |
|---|---|
| Height | `control-h`; `control-h-lg` on the login page and touch widths |
| Padding | 0 `space-4` |
| Radius | `radius-sm` |
| Type | 14.5 px, weight 600 |
| Icon | optional, left, 20 px, 8 px from the label |
| Distance between buttons | `space-2` to 10 px |

| Variant | Fill | Border | Text | Use |
|---|---|---|---|---|
| Primary | `primary` | none | `on-primary` | The one main action of a view |
| Secondary | `surface` | 1 px `line-strong` | `ink` | Export, import, filter, paging |
| Destructive | `surface` | 1 px `danger` | `danger-text` | Delete |
| Link | none | none | `primary` | Jump into a record |

At most one primary button per view. The destructive button stands apart from the save buttons, on the opposite side, and always leads through a confirmation. Labels are sentence case and start with a verb (“Add sample”). A button with only an icon is 44 × 44 px and has an `aria-label`.

## Link

`primary`; not underlined at rest inside tables and navigation, underlined in running text and on hover. Links that leave CGDB say so in their text; no icon-only external links.

## Text field

| Part | Value |
|---|---|
| Label | above, `label` style, `ink`, 6 px from the field |
| Field | height `control-h` (login `control-h-lg`), padding 0 14 px, border 1 px `line-strong`, radius `radius-sm`, background `surface`, text `ink` 15 px (login 16 px) |
| Help text | below, `small`, `ink-muted`, 6 px from the field |
| Error | border `danger`; message below in `danger-text`, `small`, with icon `error` 16 px; replaces the help text |
| Read-only | background `surface-sunken`, no border change |

Every field has a visible label. A placeholder never replaces a label and is not used for format hints; those go into the help text. The unit or range is part of the label (“Depth (cm)”). Required fields are marked in the label; optional ones are not.

## Select

Like a text field, with the icon `arrow_drop_down` at the right, 8 px from the edge. An empty choice reads “—”. As a filter above a list: a secondary button with the filter's name and the same icon; once set, the chosen value stands in the button.

## Checkbox

Box 20 × 20 px, radius 4 px, border 1.5 px `line-strong`, background `surface`. Checked: filled `primary`, border `primary`, icon `check` 16 px in `on-primary`. Label to the right, 10 px away. The whole row is the target and is at least `control-h` high. An unavailable option is set in `ink-muted` and says why in brackets.

Radio buttons and switches follow the same measures (20 px, 1.5 px `line-strong`, `primary` when on); they are not drawn yet.

## Search field

A text field with a visible or visually hidden label, at most 300 px wide above a list, first in the filter row.

## Filter row

Above a list, inside the same card as the table: search field, then filter buttons, 10 px apart, wrapping. Active filters show their value in their buttons. Once a filter is set, a link button clears all of them.

## Chip

Names an analysis type or a state. Not interactive.

| Measure | Value |
|---|---|
| Type | 12.5 px, weight 500 |
| Padding | 3 px 8 px |
| Radius | 5 px |
| Dot (analysis type) | 8 px, round, 5 to 6 px before the text |

| Variant | Background | Text |
|---|---|---|
| Neutral, Draft | `surface-sunken` | `ink` |
| Analysis type | `surface-sunken` | `ink`, dot in the type's `cat-*` colour |
| Reviewed | `primary-tint` | `primary-strong` |
| Accepted | `success-tint` | `success-text` |
| Rejected, Failed | `danger-tint` | `danger-text` |
| Overdue, missing raw data | `warning-tint` | `warning-text`, icon `warning` 14 px |
| Selected | `core-tint` | `core-chip-text` |

The word carries the meaning; the colour helps to find it again.

## Version chip

Login page and release material only. `eyebrow` at 13 px, padding 6 px 10 px, radius `radius-sm`, background `sidebar`, text `on-sidebar-strong`; in the dark theme with a 1 px `line-strong` border. Reads “CGDB 2”: the major version, never the exact one.

## Message

Stands above the content it refers to and says in one sentence what is the matter.

| Measure | Value |
|---|---|
| Padding | 12 px 14 px |
| Radius | `radius-sm` |
| Icon | 20 px, left, 10 px from the text, aligned to the first line |
| Type | 14.5 px, line height 1.45 |
| Distance between messages | 10 px |

| Kind | Background | Text | Icon | Role |
|---|---|---|---|---|
| Error | `danger-tint` | `danger-text` | `error` | `alert` |
| Warning | `warning-tint` | `warning-text` | `warning` | `alert` |
| Success | `success-tint` | `success-text` | `check_circle` | `status` |
| Information | `primary-tint` | `primary-strong` | `info` | `status` |

An error above a form is repeated at the field. No exclamation marks, no blame; where possible the next step is named.

## Table

| Part | Value |
|---|---|
| Container | `surface`, 1 px `line`, `radius-md`; scrolls sideways when narrower than its content |
| Head | background `surface-sunken`, 13 px weight 600, `ink-muted`, padding 11 px 14 px, 1 px `line` below |
| Row | at least `row-h`, padding 11 px 14 px, 14 px, separated by 1 px `surface-sunken`; no line under the last row |
| First column | names the row (`<th scope="row">`), weight 500, carries the link to the record; identifiers in `data` |
| Numbers | right-aligned, `tabular-nums`; the unit stands in the column head |
| Selected row | background `primary-tint` |
| Hovered row | background `surface-sunken` |
| States | as chips, never as a coloured row |
| Sortable head | the head is a button; the sort direction is shown by an arrow and by `aria-sort` |

No zebra striping in new templates. Empty cells show “—”.

## Pagination

Left the position (“1–100 of 1,284 samples”, `small`, `ink-muted`, thousands separated), right “Previous” and “Next” as secondary buttons, 8 px apart. On the first page “Previous” is disabled, not hidden. On touch widths both buttons share the width.

## Tabs

Divide the page of a record into sections and analyses.

| Part | Value |
|---|---|
| Bar | 1 px `line` below; tabs 22 px apart; wraps to a second row, never cut off |
| Tab | at least 44 px high, 15 px weight 500, `ink` |
| Active | weight 600, `primary-strong`, 2 px `primary` line at the bottom, `aria-current="page"` |
| Counter | 12.5 px weight 600, padding 1 px 7 px, radius 10 px, background `surface-sunken`, text `ink` |
| Missing raw data | tab and counter in `warning-text`, counter on `warning-tint` with icon `warning` 14 px |
| No measurements | tab in `ink-muted`, no counter |

## Card

`surface`, 1 px `line`, `radius-md`, padding `space-5`. Title in `h2` with 12 px below. A link that refers to the whole card (“All 14 active”) stands at the right of the title row. A card that is a link as a whole changes its border to `line-strong` on hover.

## Stat tile

The total of a record type on the start page.

| Part | Value |
|---|---|
| Tile | a card, padding 18 px `space-5`, parts 10 px apart; a link as a whole |
| Title | 14 px, `ink-muted` |
| Number | `metric` |
| Sparkline | 110 × 24, 1.5 px, `primary`; the last segment dashed (`3 3`) because the current month is not over |
| Comparison | 12.5 px `ink-muted`, the newer number in `ink` weight 600 (“**46** vs 31”) |

Four tiles in a row from 1024 px, two below.

## Share bar and legend

A bar of segments, each as wide as its count.

| Part | Value |
|---|---|
| Bar | 8 px high, segments fully round, 2 px apart |
| Colours | `stage-1`, `stage-2`, `stage-3`, then `stage-rest` |
| Empty | one track in `surface-sunken` |
| Legend | below, items 12 px apart: dot 8 to 10 px, label `small` in `ink-muted`, count in `ink` weight 600 |

Segments with a count of zero are left out of bar and legend. The bar itself is hidden from assistive technology; the legend carries the numbers.

## Bar list

One row per category: label left, value right (`tabular-nums`), below a track 4 to 8 px high in `surface-sunken` with a fill in `primary`. All bars of one list share one colour, because they show amounts, not identities.

## To-do list

Rows that each open a list or a record. Count or icon in a 40 px column, label, optional due date, the icon `arrow_forward` at the right in `primary`. A fault (overdue, failed) shows its count in `warning-text` and its date as a warning chip. The whole row is the link and is at least `row-h` high.

## Sidebar navigation

| Part | Value |
|---|---|
| Container | 248 px wide, padding 20 px 12 px, groups 20 px apart |
| Head | mark 30 px, “CGDB” 21 px weight 600, 10 px apart; a link to the start page |
| Group title | `eyebrow` at 11.5 px, padding 0 12 px 6 px |
| Item | height `control-h`, padding 0 12 px, radius `radius-sm`, icon 20 px, 12 px to the label, 14.5 px |
| Collapsed group | its title and the icon `chevron_right`, a button with `aria-expanded` |
| Version | `data` at 12 px, at the bottom: `v2.2.0 “Arica”`, for superusers only |

| Role | Variant A (light) | Variant B (dark) |
|---|---|---|
| Surface | `ground`, 1 px `line` at the right | `sidebar` |
| Item text | `ink` | `on-sidebar` |
| Icons, group titles, version | `ink-muted` | `on-sidebar-muted` |
| Active item | `primary-tint`, text and icon `primary-strong`, weight 600 | `sidebar-active`, text and icon `on-sidebar-strong`, weight 600 |
| Hovered item | `surface-sunken` | `sidebar-active` |
| Mark | `cgdb-mark.svg` (light theme), `cgdb-mark-on-dark.svg` (dark theme) | `cgdb-mark-on-dark.svg` in both themes |

**Variant A** follows the theme and is the one used while CGDB runs on django-unfold. **Variant B** is dark in both themes and is meant for an interface of CGDB's own. An installation uses one variant.

The active item has `aria-current="page"`. Below 1280 px the sidebar is behind a menu button in the header.

The exact version is shown only after login and only to superusers. Public pages show at most the major version and the codename, because the exact version helps to match an installation against known vulnerabilities.

## Empty state

In place of a list's table: icon 40 px in `ink-muted`, one sentence in `body` that says whether filters are active, and the button to add a record (primary when nothing exists yet, secondary beside “Clear filters” when filters hide everything). Centred in the card, 48 px padding.

## Error page (no access)

Inside the normal frame, so that the sidebar stays in reach. Icon `lock` 40 px in `ink-muted`, title in `h1`, the explanation in `body` limited to about 60 characters per line, then “Dashboard” (primary) and “Go back” (secondary). The wording is the one in `templates/403.html`.

## Confirmation before deleting

Every destructive action leads through a step that names what will be deleted and how many related records go with it. The confirming button is the destructive variant and repeats the verb (“Delete 3 samples”); the way back is the secondary button and has the focus first. Whether this is a page or a dialog is not specified yet.
