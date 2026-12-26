# Upgrading Unfold

The admin uses [django-unfold](https://github.com/unfoldadmin/django-unfold). Unfold is still at 0.x and changes settings, options and template markup between minor versions. `pyproject.toml` therefore allows only one minor version, for example `django-unfold>=0.112,<0.113`. Dependabot proposes Unfold updates as a pull request of their own, outside the weekly group of Python updates.

## Template overrides

CGDB replaces seven of Unfold's templates. An override is a copy of Unfold's file from the version named in its first lines, with a small change. After an upgrade, Unfold's new markup reaches these pages only if the copy is refreshed.

| Template in `templates/` | Change against Unfold |
|---|---|
| `admin/change_list_results.html` | The empty list passes the preserved filters on, so its add button keeps them, e.g. the sample of an analysis list. |
| `unfold/helpers/header_title.html` | The breadcrumbs pass through `analysis_breadcrumbs` (`prototype/templatetags/sample_tabs.py`): an analysis page starts at the samples, because analyses have no app page, and a sample's analysis page names the sample. |
| `unfold/helpers/add_link.html` | The add button shows its text, "Add sample", instead of a bare "+", and is left out on the add form itself. |
| `unfold/helpers/fieldset_row.html` | A fieldset line with several fields, such as `("age", "age_error")`, shows them side by side with their labels above; Unfold puts each field on a row of its own. |
| `unfold/helpers/tab_items.html` | A tab with an `analysis` key shows the sample's number of measurements of that type (`analysis_tab_count`). |
| `admin/index.html` | The dashboard. It is CGDB's own page and shares only the name with Unfold's. |
| `admin/login.html` | The login page shows the illustration of the major version beside the form, or above it below 960 px. It names the major version only: the page is public, and the exact version would point to known vulnerabilities. Unfold's `LOGIN["image"]` would crop the illustration and show it only from 1280 px. The fields, the button and Django's error texts stay Unfold's; the styles are in `static/css/login.css`. |

A model with a tab bar in `UNFOLD["TABS"]` loses the tabs of its inlines. The sample therefore shows its custody history as a read-only field in the fieldset tab "Custody", not as an inline.

`static/css/styles.css` also changes two of Unfold's colour variables in dark mode: `--color-primary-500` and `--color-primary-400` take the values of the lighter palette shades 300 and 200, because Unfold colours active and hovered text with them. Surfaces with `dark:bg-primary-500` keep the palette's own shade 500, so that the segments of the share bars on the start page stay distinct. The action bar, which puts white text on that surface, takes shade 600 instead, because white on 500 has less than 4.5:1. `prototype/tests/test_dark_mode_contrast.py` checks that these values match the palette in `prototype/unfold_settings.py` and that their contrast is at least 4.5:1. The palettes themselves come from `design/tokens.json`, which `prototype/tests/test_design_tokens.py` compares them with. If the palette changes, change `design/tokens.json`, `prototype/unfold_settings.py` and the values in the CSS together.

`prototype/tests/test_unfold_overrides.py` fails when the installed Unfold has a different minor version than the one the overrides were checked against, and when a file in `templates/` replaces an Unfold template that is not in this table.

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
