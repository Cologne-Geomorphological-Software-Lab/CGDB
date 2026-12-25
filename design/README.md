# Design tokens

`tokens.json` holds every colour, font, spacing, radius, shadow and control size of the CGDB design, with a description of where each value is used. It is the only source of these values: a colour that is missing elsewhere is taken from here, not invented. `static/css/tokens.css` and the `primary` and `base` palettes in `prototype/unfold_settings.py` repeat the values CGDB uses, by hand and without a build step. To change a value, change it in `tokens.json` and in the files that repeat it. `prototype/tests/test_design_tokens.py` fails while they disagree.
