# Accessibility

Target: WCAG 2.2 level AA.

- **Contrast:** text 4.5:1; large text (from 24 px, or 18.66 px bold), edges of controls and graphic marks 3:1. The pairs under [Measured contrast](foundations.md#measured-contrast) are computed from the tokens; a new pair is measured before it is used.
- **Colour alone** never carries meaning: states have a word or icon, selection on the map has a ring, series have a legend or labels.
- **Keyboard:** everything is reachable and operable by keyboard in a sensible order; the focus ring is always visible; no keyboard trap; the tab order follows the visual order.
- **Targets:** 40 × 40 px, on touch widths 44 × 44 px.
- **Names:** every control has an accessible name; icon buttons an `aria-label`; fields a `<label>`; tables a head with `scope`; the active navigation item and tab `aria-current`; toggles `aria-pressed`; collapsing groups `aria-expanded`.
- **Messages:** errors and warnings use `role="alert"`, confirmations and information `role="status"`. An error is tied to its field with `aria-describedby`, and the field has `aria-invalid="true"`.
- **Reflow:** at 320 px width and at 400 % zoom nothing needs scrolling in two directions except data tables and the map.
- **Text spacing and zoom:** text can be enlarged to 200 % without loss. Text sizes in components do not prevent this.
- **Motion:** none that is essential; `prefers-reduced-motion` is respected.
- **Language and images:** the page has a `lang`; decorative images have an empty alternative text. The login illustration is decorative; its content is in the caption.

Not covered by the checks so far: tests with screen readers and on real devices.
