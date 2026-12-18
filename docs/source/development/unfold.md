# Upgrading Unfold

The admin uses [django-unfold](https://github.com/unfoldadmin/django-unfold). Unfold is still at 0.x and changes settings, options and template markup between minor versions. `pyproject.toml` therefore allows only one minor version, for example `django-unfold>=0.112,<0.113`. Dependabot proposes Unfold updates as a pull request of their own, outside the weekly group of Python updates.

## Template overrides

CGDB replaces five of Unfold's templates. An override is a copy of Unfold's file from the version named in its first lines, with a small change. After an upgrade, Unfold's new markup reaches these pages only if the copy is refreshed.

| Template in `templates/` | Change against Unfold |
|---|---|
| `admin/change_list_results.html` | The empty list passes the preserved filters on, so its add button keeps them, e.g. the sample of an analysis list. |
| `unfold/helpers/header_title.html` | The first breadcrumb of an analysis page leads to the samples, because analyses have no app page. |
| `unfold/helpers/add_link.html` | The add button shows its text, "Add sample", instead of a bare "+", and is left out on the add form itself. |
| `unfold/helpers/tab_items.html` | On a page with its own tab bar, such as a sample, the page's tab is marked only while no inline tab is open, e.g. "Custody history". |
| `admin/index.html` | The dashboard. It is CGDB's own page and shares only the name with Unfold's. |

`static/css/styles.css` also changes two of Unfold's colour variables in dark mode: `--color-primary-500` and `--color-primary-400` take the values of the lighter palette shades 300 and 200, because Unfold colours active and hovered text with them. `prototype/tests/test_dark_mode_contrast.py` checks that these values match the palette in `prototype/unfold_settings.py` and that their contrast against the dark background is at least 4.5:1. If the palette changes, change the values in the CSS as well.

`prototype/tests/test_unfold_overrides.py` fails when the installed Unfold has a different minor version than the one the overrides were checked against, and when a file in `templates/` replaces an Unfold template that is not in this table.

## Steps

Check for a new Unfold version once per quarter, or when Dependabot opens its pull request.

1. Read Unfold's release notes for every minor version in between. Look for renamed or removed options (`0.104` renamed the inline option `hide_title` to `show_title`) and for changes to the templates in the table.
2. Raise the bounds in `pyproject.toml` and run `uv lock`.
3. For each override, compare it with the new file under `unfold/templates/` in the installed package, copy the new file and apply the change from the table again. Update the version in its first lines.
4. Update `UNFOLD_CHECKED` in `prototype/tests/test_unfold_overrides.py` and run the tests.
5. Open the dashboard, a list, a list without results, an add form, a change form with inlines and an analysis page of a sample, and look at each.
