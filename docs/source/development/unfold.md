# Upgrading Unfold

The admin uses [django-unfold](https://github.com/unfoldadmin/django-unfold). Unfold is still at 0.x and changes settings, options and template markup between minor versions. `pyproject.toml` therefore allows only one minor version, for example `django-unfold>=0.112,<0.113`. Dependabot proposes Unfold updates as a pull request of their own, outside the weekly group of Python updates.

## Template overrides

CGDB replaces eight of Unfold's templates. An override is a copy of Unfold's file from the version named in its first lines, with a small change. After an upgrade, Unfold's new markup reaches these pages only if the copy is refreshed.

| Template in `templates/` | Change against Unfold |
|---|---|
| `admin/change_list_results.html` | The empty list passes the preserved filters on, so its add button keeps them, e.g. the sample of an analysis list. |
| `unfold/helpers/header_title.html` | The breadcrumbs pass through `analysis_breadcrumbs` (`prototype/templatetags/sample_tabs.py`): an analysis page starts at the samples, because analyses have no app page, and a sample's analysis page names the sample. |
| `unfold/helpers/add_link.html` | The add button shows its text, "Add sample", instead of a bare "+", and is left out on the add form itself. |
| `unfold/helpers/empty_results.html` | The sentence under "No results found" says whether filters or a search are active ("No samples match the filters or the search.") or the list is empty ("There are no samples yet."). "Reset filters" appears only when a filter or a search is active; Unfold shows it on every list that has filters. |
| `unfold/helpers/fieldset_row.html` | A fieldset line with several fields, such as `("age", "age_error")`, shows them side by side with their labels above; Unfold puts each field on a row of its own. |
| `unfold/helpers/tab_items.html` | A tab with an `analysis` key shows the sample's number of measurements of that type (`analysis_tab_count`). |
| `admin/index.html` | The dashboard. It is CGDB's own page and shares only the name with Unfold's. |
| `admin/login.html` | The login page shows the illustration of the major version beside the form, or above it below 960 px. It names the major version only: the page is public, and the exact version would point to known vulnerabilities. Unfold's `LOGIN["image"]` would crop the illustration and show it only from 1280 px. The fields, the button and Django's error texts stay Unfold's; the styles are in `static/css/login.css`. |

A model with a tab bar in `UNFOLD["TABS"]` loses the tabs of its inlines. The sample therefore shows its custody history as a read-only field in the fieldset tab "Custody", not as an inline.

`static/css/styles.css` also changes two of Unfold's colour variables in dark mode: `--color-primary-500` and `--color-primary-400` take the values of the lighter palette shades 300 and 200, because Unfold colours active and hovered text with them. Surfaces with `dark:bg-primary-500` keep the palette's own shade 500, so that the segments of the share bars on the start page stay distinct. The action bar, which puts white text on that surface, takes shade 600 instead, because white on 500 has less than 4.5:1. `prototype/tests/test_dark_mode_contrast.py` checks that these values match the palette in `prototype/unfold_settings.py` and that their contrast is at least 4.5:1. The palettes themselves come from `design/tokens.json`, which `prototype/tests/test_design_tokens.py` compares them with. If the palette changes, change `design/tokens.json`, `prototype/unfold_settings.py` and the values in the CSS together.

`prototype/tests/test_unfold_overrides.py` fails when the installed Unfold has a different minor version than the one the overrides were checked against, and when a file in `templates/` replaces an Unfold template that is not in this table.

## Unfold and the design

The [design pages](../design/index.md) describe the target. In the places below, Unfold's markup decides how a page looks, and it differs from the design. The values are those of Unfold 0.112.0; check them again after an upgrade.

| Part | Unfold 0.112.0 | Design | How to get there |
|---|---|---|---|
| List table (`admin/change_list_results.html`) | `bg-white`, border `base-200`, `shadow-xs`; dark `bg-base-900`, which is also the colour of the page ground | `surface`, border `line`, no shadow | CSS |
| Corners | `rounded-default` is `var(--border-radius, 6px)`; `BORDER_RADIUS` (`6px` in CGDB) sets it for every element at once | `radius-sm` (6 px) for controls, `radius-md` (8 px) for cards | Keep the setting; 8 px on cards needs CSS |
| Sidebar group titles (`#nav-sidebar-apps h2`) | `font-semibold text-sm`, colour `font-important` | `eyebrow` at 11.5 px in `ink-muted` | CSS in `static/css/styles.css` (#480) |
| Sidebar items (`unfold/helpers/app_list.html`) | `h-[38px]`, `gap-3`, icon 18 px; the active item has the class `active`, `bg-base-100 text-primary-600`, dark `bg-white/[.06] text-primary-500` | 40 px, icon 20 px, active item `primary-tint` and `primary-strong` | CSS in `static/css/styles.css` (#480), for the height and the active item; the icons keep 18 px |
| Version beside the site name (`unfold/helpers/site_branding.html`) | `SITE_VERSION`, a callable that gets the request; text beside the site name | `data` style at the bottom of the sidebar, superusers only | `site_version` in `prototype/unfold_settings.py` (#480) returns the version for superusers and nothing for everyone else; Plex Mono comes from CSS. It stays beside the site name, because the bottom of the sidebar needs a template copy |
| Header bar (`unfold/helpers/header.html`) | `h-16` bar with breadcrumbs, search, theme switch and user menu | No bar | Keep the bar; a page without it needs a template copy |
| Labels of `@display(label=…)` (`unfold/helpers/label.html`) | `info`, `success`, `warning` and `danger` take Tailwind's blue, green, orange and red, `primary` the primary palette; none of them are tokens | Chips in token colours | CSS or a template of CGDB's own. The sample status uses `primary`, `success`, `danger` and `default` only (#478). Warnings pass `class="cgdb-warning-chip"` instead of the type `warning`, which takes the `warning-tint` and `warning-text` tokens (#477) |

A rule that overrides Unfold goes into `static/css/styles.css` with a comment naming its issue, and is listed on this page. Unfold's classes can change with any minor version, so each such rule is part of step 5 below.

## Filters

Every list shows its filters above the list and applies them with a button: `list_filter_sheet = False` and `list_filter_submit = True`. Each filter is one of Unfold's classes from `unfold.contrib.filters.admin`, such as `ChoicesDropdownFilter`, `RelatedDropdownFilter`, `BooleanRadioFilter` or `RangeDateFilter`, or `VisibleRelatedDropdownFilter` from `prototype/filters.py`, which offers only the records the user may view. A field name on its own gives Django's list of links, which looks different.

## Field help

The explanations under the form fields are the `help_text` of the model fields; units go into `verbose_name` as `[unit]`. A field gets a help text only when it says more than its label: what the value is for, its limits, where it comes from, or what a symbol such as "U [ppm]" stands for. "Sample: the sample that was measured" says nothing new and is left out. The data model reference renders the same texts with the `model-fields` directive (`docs/source/_ext/model_fields.py`).

## Steps

Check for a new Unfold version once per quarter, or when Dependabot opens its pull request.

1. Read Unfold's release notes for every minor version in between. Look for renamed or removed options (`0.104` renamed the inline option `hide_title` to `show_title`) and for changes to the templates in the table.
2. Raise the bounds in `pyproject.toml` and run `uv lock`.
3. For each override, compare it with the new file under `unfold/templates/` in the installed package, copy the new file and apply the change from the table again. Update the version in its first lines.
4. Update `UNFOLD_CHECKED` in `prototype/tests/test_unfold_overrides.py` and run the tests.
5. Open the dashboard, a list, a list without results, an add form, a change form with inlines and an analysis page of a sample, and look at each.
