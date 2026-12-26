# Map

```{design-tokens} color
:names: map-land map-water map-water-line map-contour
```

| Element | Value |
|---|---|
| Location | point 12 px in `primary`, 3 px ring in `surface` |
| Selected location | point 14 px in `core`, 3 px ring in `surface`, a second ring in `core`; selection is shown by shape and colour |
| Literature location | smaller (10 px), same colours; told apart by shape, as in the legend |
| Cluster | circle with the count in `on-primary` on `primary` |
| Panels over the map | `surface`, 1 px `line`, `radius-md`, `shadow-float`, 12 px from the map edge |
| Layer panel | title 14 px weight 600, then [checkboxes](components.md#checkbox) |
| Tool bar | vertical, 4 px padding, tools 44 × 44 px with `aria-label`, 2 px apart; the active tool filled `primary` with `on-primary` (`aria-pressed="true"`) |
| Popup | a panel with the identifier in `data`, the name in `label`, up to four facts in `small`, one link button |

Layer colours that carry meaning in the existing map (study areas, transects, unsaved edits) are data colours of the map and are specified with the map's legend, not here.
