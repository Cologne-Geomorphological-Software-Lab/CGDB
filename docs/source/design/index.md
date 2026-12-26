# About the design pages

These pages specify how CGDB looks and reads: brand, colours, type, layout, components, data graphics, the map, the login series, accessibility and writing. They describe the design, not its implementation; how it maps onto django-unfold is in [Unfold](../development/unfold.md).

Every value in the tables comes from `design/tokens.json` when the documentation is built. A colour, size or radius that is not a token is not used; a missing value is added to `design/tokens.json` first.

**Must** marks a rule that a review rejects when broken; **should** is the default, to be left only with a stated reason.

## Where the rules apply

The rules are binding for new interfaces and for components that are rebuilt anyway. Existing pages do not have to be changed to follow them. Where Unfold does not allow a rule to be followed, the pull request says so.

## Not yet specified

These exist in CGDB or will be needed, and have no drawing and no rule yet. Until they do, Unfold's own form is used and only the tokens apply.

- Confirmation dialog or page, modal dialogs in general
- Toast or transient notification
- Loading indicator, skeleton, progress of an import
- Date and time picker, file upload, autocomplete with many values
- Radio button and switch (measures in [Checkbox](components.md#checkbox), no drawing)
- Tooltip
- Inline editing in lists, bulk action bar
- Nested data (inlines) inside a form
- Print layout and PDF export
- E-mail templates
- The documentation site's theme beyond its logo
- Charts other than those on the start page and the grain size view
- Map legend and the colours of the map's own layers

The licence of the login illustrations and the rules for showing the logo beside other marks are open ([#457](https://github.com/Cologne-Geomorphological-Software-Lab/CGDB/issues/457)).
