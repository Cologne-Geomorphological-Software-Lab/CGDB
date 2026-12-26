"""Unfold admin configuration: sidebar, tabs, branding, and callbacks."""

from __future__ import annotations

import contextlib
import re
from typing import TYPE_CHECKING, Any, cast

from django.templatetags.static import static
from django.urls import reverse, reverse_lazy
from django.utils.translation import gettext_lazy as _

from prototype.login_artwork import VERSION, current_artwork

if TYPE_CHECKING:
    from collections.abc import Callable

    from django.contrib.auth.models import AnonymousUser, User
    from django.http import HttpRequest

_UNSET = object()

# The published documentation; the sidebar and the field reference link of
# the forms lead there (#409).
DOCS_URL = "https://cologne-geomorphological-software-lab.github.io/CGDB/"


def sample_pk_from_request(request: HttpRequest) -> str | None:
    """Extract the current sample PK from the request URL context.

    Covers four cases:
    1. On the Sample changeform or custom sub-view: /admin/field_data/sample/<pk>/...
    2. On a measurement changelist/add form: ?sample__id__exact=<pk> or ?sample=<pk>
    3. On a measurement add form reached via "Add" button: ?_changelist_filters=sample__id__exact%3D<pk>
    4. On a measurement changeform: look up the FK via DB

    Result is cached on the request object so the 7 link functions (called once
    per tab render) do not each trigger a separate DB query.
    """
    cached = getattr(request, "cgdb_sample_pk", _UNSET)
    if cached is not _UNSET:
        return cast("str | None", cached)

    result = _compute_sample_pk(request)
    cast("Any", request).cgdb_sample_pk = result
    return result


def _has_sample_context(request: HttpRequest) -> bool:
    """Whether the request belongs to one sample; used as the tabs' permission.

    Without a sample, every link function below falls back to a global
    list. On the sample add form that sent users who wanted to add a
    measurement to the new sample to the list of all measurements, and the
    form's entries were lost on the way (#271). Unfold hides tab items whose
    permission callback returns False.
    """
    return sample_pk_from_request(request) is not None


def sample_analysis_counts(
    request: HttpRequest,
) -> dict[str, tuple[int, bool]]:
    """Rows and "raw data missing" per analysis type of the request's sample.

    Keyed by AnalysisType.key, for the numbers on the sample's tabs (#219);
    empty without a sample. One query, cached on the request like the
    sample's primary key.
    """
    cached = getattr(request, "cgdb_analysis_counts", None)
    if cached is not None:
        return cast("dict[str, tuple[int, bool]]", cached)

    from field_data.analyses import analysis_counts
    from field_data.models import Sample

    pk = sample_pk_from_request(request)
    result: dict[str, tuple[int, bool]] = {}
    if pk is not None:
        with contextlib.suppress(Sample.DoesNotExist):
            result = {
                analysis.key: (count, raw_missing)
                for analysis, count, raw_missing in analysis_counts(int(pk))
            }
    cast("Any", request).cgdb_analysis_counts = result
    return result


def _compute_sample_pk(request: HttpRequest) -> str | None:
    m = re.search(r"/field_data/sample/(\d+)/", request.path)
    if m:
        return m.group(1)

    from field_data.utils import extract_sample_pk_from_get

    pk = extract_sample_pk_from_get(request.GET)
    if pk:
        return pk

    for url_frag, model_name in (
        ("grainsize", "GrainSize"),
        ("luminescencedating", "LuminescenceDating"),
        ("radiocarbondating", "RadiocarbonDating"),
        ("counting", "Counting"),
        ("microxrfmeasurement", "MicroXRFMeasurement"),
        ("genericmeasurement", "GenericMeasurement"),
        ("cosmogenicnuclidedating", "CosmogenicNuclideDating"),
    ):
        m = re.search(rf"/analysis/{url_frag}/(\d+)/", request.path)
        if m:
            try:
                from django.apps import apps
                from django.core.exceptions import ObjectDoesNotExist

                obj = (
                    apps.get_model("analysis", model_name)
                    .objects.only("sample_id")
                    .get(pk=m.group(1))
                )
                return str(obj.sample_id)
            except (LookupError, ObjectDoesNotExist, ValueError):
                return None

    return None


def _sample_link(request: HttpRequest) -> str:
    pk = sample_pk_from_request(request)
    if pk:
        return reverse("admin:field_data_sample_change", args=[pk])
    return reverse("admin:field_data_sample_changelist")


def _generic_measurement_link(request: HttpRequest) -> str:
    pk = sample_pk_from_request(request)
    if pk:
        return reverse(
            "admin:field_data_sample_genericmeasurement",
            args=[pk],
        )
    return reverse("admin:analysis_genericmeasurement_changelist")


def _grainsize_link(request: HttpRequest) -> str:
    pk = sample_pk_from_request(request)
    if pk:
        return reverse("admin:field_data_sample_grainsize", args=[pk])
    return reverse("admin:analysis_grainsize_changelist")


def _luminescence_link(request: HttpRequest) -> str:
    pk = sample_pk_from_request(request)
    if pk:
        return reverse(
            "admin:field_data_sample_luminescencedating",
            args=[pk],
        )
    return reverse("admin:analysis_luminescencedating_changelist")


def _radiocarbon_link(request: HttpRequest) -> str:
    pk = sample_pk_from_request(request)
    if pk:
        return reverse(
            "admin:field_data_sample_radiocarbondating",
            args=[pk],
        )
    return reverse("admin:analysis_radiocarbondating_changelist")


def _counting_link(request: HttpRequest) -> str:
    pk = sample_pk_from_request(request)
    if pk:
        return reverse("admin:field_data_sample_counting", args=[pk])
    return reverse("admin:analysis_counting_changelist")


def _microxrf_link(request: HttpRequest) -> str:
    pk = sample_pk_from_request(request)
    if pk:
        return reverse(
            "admin:field_data_sample_microxrfmeasurement",
            args=[pk],
        )
    return reverse("admin:analysis_microxrfmeasurement_changelist")


def _cosmogenic_link(request: HttpRequest) -> str:
    pk = sample_pk_from_request(request)
    if pk:
        return reverse(
            "admin:field_data_sample_cosmogenicnuclidedating",
            args=[pk],
        )
    return reverse("admin:analysis_cosmogenicnuclidedating_changelist")


def _maintenance_runs_link(group: str) -> Callable[[HttpRequest], str]:
    """Link to the maintenance runs of one tab: open, finished or all (#190).

    Imported at request time: the settings load before the apps.
    """

    def link(_request: HttpRequest) -> str:
        from orchestration.admin import (
            FINISHED_STATUSES,
            OPEN_STATUSES,
            status_filter,
        )

        statuses = {
            "open": OPEN_STATUSES,
            "finished": FINISHED_STATUSES,
            "all": OPEN_STATUSES + FINISHED_STATUSES,
        }[group]
        changelist = reverse("admin:orchestration_maintenancerun_changelist")
        return f"{changelist}?{status_filter(statuses)}"

    return link


def site_version(request: HttpRequest) -> str | None:
    """Return the version beside the site name, for superusers only (#480).

    The exact version helps to match an installation against known
    vulnerabilities, so no other user sees it.
    """
    # Unfold also builds the context of the login page, for AnonymousUser.
    user = cast("User | AnonymousUser", request.user)
    if not user.is_superuser:
        return None
    return f"v{VERSION} \u201c{current_artwork().codename}\u201d"


UNFOLD = {
    # One product name (#274): the sidebar header, and the end of every
    # browser tab title ("Samples | CGDB"). Without SITE_TITLE, Unfold falls
    # back to "Django site admin" and ignores admin.site.site_title.
    "SITE_HEADER": "CGDB",
    "SITE_TITLE": "CGDB",
    "SITE_URL": "/",
    "SITE_VERSION": site_version,
    # SITE_ICON (not SITE_LOGO): Unfold renders SITE_LOGO alone, with no
    # header text next to it — it assumes a full logo image already has a
    # wordmark baked in. Our icon is a plain mark with no text, so SITE_ICON
    # is what pairs it with the SITE_HEADER text ("CGDB") above.
    "SITE_ICON": {
        "light": lambda _: static("assets/cgdb-mark.svg"),
        "dark": lambda _: static("assets/cgdb-mark-on-dark.svg"),
    },
    "DASHBOARD_CALLBACK": "prototype.dashboard.dashboard_callback",
    "SITE_FAVICONS": [
        # A dark tile, readable on light and dark tabs; the PNGs remain for
        # browsers that do not take SVG favicons.
        {
            "rel": "icon",
            "sizes": "any",
            "type": "image/svg+xml",
            "href": lambda _: static("assets/favicon.svg"),
        },
        {
            "rel": "icon",
            "sizes": "16x16",
            "type": "image/png",
            "href": lambda _: static("assets/cgdb-icon-16.png"),
        },
        {
            "rel": "icon",
            "sizes": "32x32",
            "type": "image/png",
            "href": lambda _: static("assets/cgdb-icon-32.png"),
        },
        {
            "rel": "icon",
            "sizes": "48x48",
            "type": "image/png",
            "href": lambda _: static("assets/cgdb-icon-48.png"),
        },
        {
            "rel": "apple-touch-icon",
            "sizes": "180x180",
            "type": "image/png",
            "href": lambda _: static("assets/cgdb-icon-180.png"),
        },
        {
            "rel": "icon",
            "sizes": "512x512",
            "type": "image/png",
            "href": lambda _: static("assets/cgdb-icon-512.png"),
        },
    ],
    "SHOW_HISTORY": True,  # show/hide "History" button, default: True
    "SHOW_VIEW_ON_SITE": False,  # show/hide "View on site" button, default: True
    "SHOW_BACK_BUTTON": True,
    "BORDER_RADIUS": "6px",
    "COLORS": {
        "font": {
            "subtle-light": "var(--color-base-500)",
            "subtle-dark": "var(--color-base-400)",
            "default-light": "var(--color-base-600)",
            "default-dark": "var(--color-base-300)",
            "important-light": "var(--color-base-900)",
            "important-dark": "var(--color-base-100)",
        },
        # Values from design/tokens.json (#451); test_design_tokens.py
        # checks them against its hex values.
        "primary": {
            "50": "oklch(97.1% 0.016 227.0)",
            "100": "oklch(93.9% 0.035 229.3)",
            "200": "oklch(88.6% 0.060 227.8)",
            "300": "oklch(80.9% 0.085 227.9)",
            "400": "oklch(70.9% 0.105 228.0)",
            "500": "oklch(59.4% 0.106 228.4)",
            "600": "oklch(49.7% 0.094 227.8)",
            "700": "oklch(42.6% 0.083 227.6)",
            "800": "oklch(35.5% 0.069 228.7)",
            "900": "oklch(28.9% 0.055 229.0)",
            "950": "oklch(22.0% 0.042 228.9)",
        },
        "base": {
            "50": "oklch(97.2% 0.003 228.8)",
            "100": "oklch(95.0% 0.005 228.8)",
            "200": "oklch(91.2% 0.009 232.4)",
            "300": "oklch(80.1% 0.017 236.8)",
            "400": "oklch(64.3% 0.026 236.2)",
            "500": "oklch(53.8% 0.029 237.3)",
            "600": "oklch(46.9% 0.027 238.2)",
            "700": "oklch(38.1% 0.026 237.5)",
            "800": "oklch(28.8% 0.029 239.1)",
            "900": "oklch(21.5% 0.026 239.7)",
            "950": "oklch(17.2% 0.020 242.3)",
        },
    },
    "SITE_DROPDOWN": [
        {
            "icon": "diamond",
            "title": _("Home"),
            "link": reverse_lazy("admin:index"),
        },
    ],
    "SIDEBAR": {
        "show_search": False,
        "show_all_applications": False,
        "collapsible": False,
        "navigation": [
            {
                "title": _("Navigation"),
                "items": [
                    {
                        "title": _("Dashboard"),
                        "icon": "dashboard",
                        "link": reverse_lazy("admin:index"),
                    },
                    {
                        "title": _("Map"),
                        "icon": "map",
                        "link": reverse_lazy("map_dashboard"),
                    },
                    {
                        "title": _("Projects"),
                        "icon": "workspaces",
                        "link": reverse_lazy(
                            "admin:prototype_project_changelist",
                        ),
                    },
                    {
                        "title": _("Literature"),
                        "icon": "menu_book",
                        "link": reverse_lazy(
                            "admin:bibliography_reference_changelist",
                        ),
                    },
                    {
                        "title": _("Documentation"),
                        "icon": "help",
                        "link": DOCS_URL,
                        "link_attrs": {"target": "_blank", "rel": "noopener"},
                    },
                ],
            },
            {
                "title": _("Field data"),
                "items": [
                    {
                        "title": _("Campaigns"),
                        "icon": "route",
                        "link": reverse_lazy(
                            "admin:field_data_campaign_changelist",
                        ),
                    },
                    {
                        "title": _("Study areas"),
                        "icon": "hexagon",
                        "link": reverse_lazy(
                            "admin:field_data_studyarea_changelist",
                        ),
                    },
                    {
                        "title": _("Locations"),
                        "icon": "pin_drop",
                        "link": reverse_lazy(
                            "admin:field_data_location_changelist",
                        ),
                    },
                    {
                        "title": _("Core sections"),
                        "icon": "view_agenda",
                        "link": reverse_lazy(
                            "admin:field_data_coresection_changelist",
                        ),
                        "permission": lambda request: request.user.has_perm(
                            "field_data.view_coresection"
                        ),
                    },
                    {
                        "title": _("Samples"),
                        "icon": "total_dissolved_solids",
                        "link": reverse_lazy(
                            "admin:field_data_sample_changelist",
                        ),
                    },
                    {
                        "title": _("Drilling methods"),
                        "icon": "construction",
                        "link": reverse_lazy(
                            "admin:field_data_drillingmethod_changelist",
                        ),
                        "permission": lambda request: request.user.has_perm(
                            "field_data.view_drillingmethod"
                        ),
                    },
                ],
            },
            {
                "title": _("Raw data"),
                "items": [
                    {
                        "title": _("Raw measurements"),
                        "icon": "storage",
                        "link": reverse_lazy(
                            "admin:analysis_rawmeasurement_changelist",
                        ),
                    },
                    {
                        "title": _("Processing"),
                        "icon": "batch_prediction",
                        "link": reverse_lazy(
                            "admin:analysis_rawprocessing_changelist",
                        ),
                    },
                    {
                        "title": _("Algorithms"),
                        "icon": "code_blocks",
                        "link": reverse_lazy(
                            "admin:analysis_algorithm_changelist",
                        ),
                    },
                ],
            },
            {
                "title": _("Laboratory"),
                "items": [
                    {
                        "title": _("Devices"),
                        "icon": "precision_manufacturing",
                        "link": reverse_lazy(
                            "admin:laboratory_device_changelist",
                        ),
                    },
                    {
                        "title": _("Methods"),
                        "icon": "science",
                        "link": reverse_lazy(
                            "admin:laboratory_method_changelist",
                        ),
                    },
                    {
                        "title": _("Manufacturers"),
                        "icon": "business_center",
                        "link": reverse_lazy(
                            "admin:laboratory_manufacturer_changelist",
                        ),
                    },
                    {
                        "title": _("Storage locations"),
                        "icon": "shelves",
                        "link": reverse_lazy(
                            "admin:logistics_storagelocation_changelist",
                        ),
                        "permission": lambda request: request.user.has_perm(
                            "logistics.view_storagelocation"
                        ),
                    },
                    {
                        "title": _("Custody events"),
                        "icon": "history",
                        "link": reverse_lazy(
                            "admin:logistics_custodyevent_changelist",
                        ),
                        "permission": lambda request: request.user.has_perm(
                            "logistics.view_custodyevent"
                        ),
                    },
                    {
                        "title": _("Orders"),
                        "icon": "assignment",
                        "link": reverse_lazy(
                            "admin:logistics_order_changelist",
                        ),
                        "permission": lambda request: request.user.has_perm(
                            "logistics.view_order"
                        ),
                    },
                ],
            },
            {
                "title": _("Raster data"),
                "items": [
                    {
                        "title": _("Datasets"),
                        "icon": "dataset",
                        "link": reverse_lazy(
                            "admin:raster_data_rasterdataset_changelist",
                        ),
                    },
                    {
                        "title": _("Raster scenes"),
                        "icon": "satellite_alt",
                        "link": reverse_lazy(
                            "admin:raster_data_rasterscene_changelist",
                        ),
                    },
                    {
                        "title": _("Data sources"),
                        "icon": "sensors",
                        "link": reverse_lazy(
                            "admin:raster_data_datasource_changelist",
                        ),
                    },
                ],
            },
            {
                "title": _("Maintenance"),
                "items": [
                    {
                        "title": _("Maintenance runs"),
                        "icon": "build",
                        "link": reverse_lazy(
                            "admin:orchestration_maintenancerun_changelist"
                        ),
                        "permission": lambda request: (
                            request.user.is_superuser
                        ),
                    },
                    {
                        "title": _("DuckDB table configs"),
                        "icon": "storage",
                        "link": reverse_lazy(
                            "admin:orchestration_duckdbtableconfig_changelist"
                        ),
                        "permission": lambda request: (
                            request.user.is_superuser
                        ),
                    },
                ],
            },
            {
                "title": _("Users & groups"),
                "items": [
                    {
                        "title": _("Researchers"),
                        "icon": "school",
                        "link": reverse_lazy(
                            "admin:prototype_researcher_changelist",
                        ),
                        "permission": lambda request: request.user.has_perm(
                            "prototype.view_researcher",
                        ),
                    },
                    {
                        "title": _("Organisations"),
                        "icon": "apartment",
                        "link": reverse_lazy(
                            "admin:prototype_organisation_changelist",
                        ),
                        "permission": lambda request: request.user.has_perm(
                            "prototype.view_organisation",
                        ),
                    },
                    {
                        "title": _("Users"),
                        "icon": "person",
                        "link": reverse_lazy(
                            "admin:auth_user_changelist",
                        ),
                        "permission": lambda request: request.user.has_perm(
                            "auth.view_user",
                        ),
                    },
                    {
                        "title": _("Groups"),
                        "icon": "group",
                        "link": reverse_lazy(
                            "admin:auth_group_changelist",
                        ),
                        "permission": lambda request: request.user.has_perm(
                            "auth.view_group",
                        ),
                    },
                    {
                        "title": _("API tokens"),
                        "icon": "key",
                        "link": reverse_lazy(
                            "admin:authtoken_tokenproxy_changelist",
                        ),
                        "permission": lambda request: (
                            request.user.is_superuser
                        ),
                    },
                ],
            },
        ],
    },
    "TABS": [
        {
            "models": ["orchestration.maintenancerun"],
            "items": [
                {
                    "title": _("Open"),
                    "link": _maintenance_runs_link("open"),
                },
                {
                    "title": _("Finished"),
                    "link": _maintenance_runs_link("finished"),
                },
                {
                    "title": _("All"),
                    "link": _maintenance_runs_link("all"),
                },
            ],
        },
        {
            "models": [
                # Sample changeform
                {"name": "field_data.sample", "detail": True},
                # Analysis changelists (rendered by our custom Sample sub-views)
                "analysis.genericmeasurement",
                "analysis.grainsize",
                "analysis.luminescencedating",
                "analysis.radiocarbondating",
                "analysis.counting",
                "analysis.microxrfmeasurement",
                "analysis.cosmogenicnuclidedating",
                # Analysis changeforms (add/edit individual records)
                {"name": "analysis.genericmeasurement", "detail": True},
                {"name": "analysis.grainsize", "detail": True},
                {"name": "analysis.luminescencedating", "detail": True},
                {"name": "analysis.radiocarbondating", "detail": True},
                {"name": "analysis.counting", "detail": True},
                {
                    "name": "analysis.microxrfmeasurement",
                    "detail": True,
                },
                {
                    "name": "analysis.cosmogenicnuclidedating",
                    "detail": True,
                },
            ],
            # "analysis" names an AnalysisType.key: its tab shows the sample's
            # number of rows of that type (#219), see tab_items.html.
            "items": [
                {
                    "title": _("Sample"),
                    "link": _sample_link,
                    "permission": _has_sample_context,
                    # Match only /field_data/sample/<pk>/change/ — not measurement sub-paths
                    "active": lambda request: bool(
                        re.search(
                            r"/field_data/sample/\d+/change/?$",
                            request.path,
                        ),
                    ),
                },
                {
                    "title": _("Generic measurements"),
                    "analysis": "generic",
                    "link": _generic_measurement_link,
                    "permission": _has_sample_context,
                    "active": lambda request: (
                        "/genericmeasurement/" in request.path
                    ),
                },
                {
                    "title": _("Grain size"),
                    "analysis": "grainsize",
                    "link": _grainsize_link,
                    "permission": _has_sample_context,
                    "active": lambda request: "/grainsize/" in request.path,
                },
                {
                    "title": _("Luminescence dating"),
                    "analysis": "luminescence",
                    "link": _luminescence_link,
                    "permission": _has_sample_context,
                    "active": lambda request: (
                        "/luminescencedating/" in request.path
                    ),
                },
                {
                    "title": _("Radiocarbon dating"),
                    "analysis": "radiocarbon",
                    "link": _radiocarbon_link,
                    "permission": _has_sample_context,
                    "active": lambda request: (
                        "/radiocarbondating/" in request.path
                    ),
                },
                {
                    "title": _("Pollen"),
                    "analysis": "counting",
                    "link": _counting_link,
                    "permission": _has_sample_context,
                    "active": lambda request: "/counting/" in request.path,
                },
                {
                    "title": _("MicroXRF"),
                    "analysis": "microxrf",
                    "link": _microxrf_link,
                    "permission": _has_sample_context,
                    "active": lambda request: (
                        "/microxrfmeasurement/" in request.path
                    ),
                },
                {
                    "title": _("Cosmogenic nuclides"),
                    "analysis": "cosmogenic",
                    "link": _cosmogenic_link,
                    "permission": _has_sample_context,
                    "active": lambda request: (
                        "/cosmogenicnuclidedating/" in request.path
                    ),
                },
            ],
        },
    ],
}
