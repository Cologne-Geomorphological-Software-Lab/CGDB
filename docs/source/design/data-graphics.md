# Data graphics

## Which colour for which job

| Job | Colour | Rule |
|---|---|---|
| Amount (one series) | `primary` | One hue. Bar lists, sparklines, a single line. |
| Ordered stages | `stage-1` … `stage-3`, `stage-rest` | One hue, lightness falls with the stage; reversed in the dark theme. |
| Identity (analysis types) | `cat-1` … `cat-7` | Fixed order, never reassigned. |
| State | status tokens | With a word or icon. Never used as a series colour. |
| Selection | `core` | One mark per view. |

## Ordered stages

```{design-tokens} color
:names: stage-1 stage-2 stage-3 stage-rest
```

Segments are 2 px apart.

## Analysis types

```{design-tokens} color
:names: cat-1-luminescence cat-2-radiocarbon cat-3-cosmogenic cat-4-grainsize cat-5-pollen cat-6-xrf cat-7-generic
```

- The order is part of the palette and does not change. According to the design handoff, neighbours stay distinguishable with protanopia and deuteranopia; CGDB has not checked this itself.
- The colour belongs to the type, not to its rank. Filtering must not repaint the remaining types.
- An eighth type gets no new colour. It is shown under “Other” in `stage-rest` until the palette has been checked again.
- Text, values and legends stay in `ink`; the colour sits beside them as a dot or mark.

## Marks

| Mark | Value |
|---|---|
| Line | 2 px (sparkline 1.5 px), round joins |
| Bar | corners 2 to 4 px at the data end, 2 px gap to its neighbour |
| Point | at least 8 px, with a 2 px ring in the surface colour where points overlap |
| Grid and axes | 1 px, `line`; axis labels `small` at 11 to 12 px in `ink-muted` |
| Reference lines (fraction bounds) | 1 px `line-strong`, dashed `3 3` |
| Incomplete period | dashed outline on `primary-tint`, or reduced opacity; said in the title text |

## Rules

- One y-axis per plot. Two measures of different scale are shown in two plots that share the x-axis. The grain size chart, with share and cumulative curve on two y-axes in two colours, is the standing exception ([#417](https://github.com/Cologne-Geomorphological-Software-Lab/CGDB/issues/417)).
- At least two series need a legend; up to four are also labelled directly.
- Every chart has a title, a text alternative (`<title>` and `<desc>`, or a table) and exact values on hover or in a table.
- Simulated or demo data is labelled as such inside the figure.
- No pie charts for more than three parts, no 3D, no gradients.
