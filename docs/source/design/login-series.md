# Login series

Each major version carries the name of a Chilean regional capital, from north to south (see [Versioning](../development/guide.md#versioning)), and the login page shows a landform of its region.

## Page

| Part | Value |
|---|---|
| Layout | illustration left (grows), form panel right (400 px basis); below 960 px the illustration on top, at least 420 px high, 340 px below 600 px |
| Illustration | SVG, viewBox `0 0 900 900`, `preserveAspectRatio="xMidYMax meet"`: fitted, never cropped, anchored to the bottom |
| Version chip | top left, 48 px / 44 px from the edges ([version chip](components.md#version-chip)); on a phone 24 px / 20 px |
| Codename | bottom left, `display`, white |
| Caption | below the codename, `data` at 13 px, white: coordinates, then name and landform type in English (“Morro de Arica · coastal headland”) |
| Panel | `surface`, padding 44 px 56 px (phone 24 px at the sides and top, 20 px at the bottom): logo lockup and theme switch at the top, form in the middle (at most 360 px wide), footer at the bottom |
| Form | title “Log in” at 30 px, the full name below in `ink-muted`, two fields and the primary button “Log in”, all 48 px high, 20 px apart |
| Footer | `data` at 13 px, `ink-muted`: the links Documentation and GitHub |

The page is public. It shows the major version in the chip and the codename, never the exact version.

States:

- **Wrong credentials:** an error [message](components.md#message) above the fields with Django's own text.
- **Locked after too many attempts:** a warning message with the waiting time; the fields and the button are disabled. Status 429 and `Retry-After` are kept. Not built yet ([#454](https://github.com/Cologne-Geomorphological-Software-Lab/CGDB/issues/454)).
- No hint text below the form, no “forgot password” link while CGDB has no such function.

## Motifs

| Version | Codename | Motif | Position | Checked |
|---|---|---|---|---|
| 2 | Arica | Morro de Arica: headland 139 m high, steep towards town and sea | 18°29′ S 70°19′ W | yes |
| 3 | Iquique | Cerro Dragón: coastal dune about 4 km long on a marine terrace | 20°17′ S 70°07′ W | yes |
| 4 | Antofagasta | La Portada: sea arch 43 m high, yellowish sandstone on black andesite, 18 km north of the city | 23°30′ S 70°26′ W | yes |
| 5 | Copiapó | Nevado Ojos del Salado: volcanic massif, 6,893 m, above Laguna Verde, which lies about 250 km by road from the city | 27°07′ S 68°32′ W | yes |
| 6 | La Serena | The stepped marine terraces of Coquimbo Bay | 29°55′ S 71°21′ W | yes |

“Checked” means that height, form and position were compared with a source; the drawing is a simplification. For Ojos del Salado the sources give heights from 6,879 to 6,900 m; 6,893 m is the figure of the most recent surveys.

Proposals for later versions, not checked: 7 Valparaíso (hills around the bay), 8 Santiago (Andean front above the basin), 9 Rancagua (Cachapoal valley), 10 Talca (no proposal yet), 11 Chillán (Nevados de Chillán), 12 Concepción (mouth of the Biobío), 13 Temuco (Llaima volcano), 14 Valdivia (estuaries and wetlands), 15 Puerto Montt (Reloncaví Sound with volcano), 16 Coyhaique (table mountains and river valley), 17 Punta Arenas (Strait of Magellan).

## Palettes

Five colours per release, each with a day value for the light theme and a night value for the dark theme.

```{design-tokens} release
```

Night only:

```{design-tokens} color
:names: rel-night-moon rel-night-window
```

## Rules for a new motif

1. **A landform that exists.** Name, height or length and position are checked against a source and named in the caption. If the motif is not in the city, this page says so.
2. **Drawing area 900 × 900.** The landform lies wholly inside. Sky, water and every shape that touches the edge run at least 3,000 units beyond it, so that fitting the image never shows a gap.
3. **Back to front:** sky, one celestial body, a distant range, the landform with one shaded side, foreground, water. The waterline lies at 620 to 640.
4. **Water in three zones** (`sea`, an intermediate step, `deep`), darkest at the bottom. The codename stands in white on the upper zones (3:1), the caption on `deep` (4.5:1).
5. **Flat areas without gradients**, at most ten tones, one direction of light. Lines only for bedding, ridges and waves.
6. **Scale through small things:** rows of houses, a lighthouse or snow patches show the size. No people, no lettering in the image.
7. **Colour travels south:** the north is warm and dry (ochre, brown); from La Serena olive tones appear; further south green, grey and ice. The water stays near `primary`.
8. **A night version for the dark theme.** The same drawing recoloured, not darkened: deep blue sky, a smaller moon in place of the sun, stars, the landform dark in its own hue with the side towards the moon lighter. Houses become a dark silhouette with single windows in the window colour, the only warm tone. The water is darker than by day and keeps its three zones.

A new motif also needs its entry in `LOGIN_ARTWORK` in `prototype/login_artwork.py` and its two SVG files in `static/assets/login/`.
