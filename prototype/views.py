"""Views for the prototype app: dashboard, map, and GeoJSON endpoints."""

from __future__ import annotations

import json
import logging
import math
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from typing import TYPE_CHECKING
from urllib.parse import urlparse

from dateutil.relativedelta import relativedelta
from django.contrib.humanize.templatetags.humanize import intcomma
from django.db.models import Count, Q, QuerySet
from django.db.models.functions import TruncMonth
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django.utils.timezone import make_aware, now
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_GET
from rest_framework.throttling import ScopedRateThrottle

from analysis.models import (
    GenericMeasurement,
    GrainSize,
    LuminescenceDating,
    RadiocarbonDating,
)
from field_data.models import Location, Sample
from prototype.access import accessible_projects
from prototype.models import Project

if TYPE_CHECKING:
    from prototype.mixins import AuthenticatedHttpRequest

logger = logging.getLogger(__name__)


_PERIOD_OPTIONS = [
    {"days": 30, "label": "30 days"},
    {"days": 90, "label": "90 days"},
    {"days": 365, "label": "1 year"},
]

_LOCATION_TYPE_LABELS = {
    "sampling_location": "Sampling Location",
    "camp": "Camp",
    "road_access": "Road Access",
    "infrastructure": "Infrastructure",
    "weather_station": "Weather Station",
    "survey_point": "Survey Point",
    "observation": "Observation",
    "other": "Other",
}


def map_dashboard(request: AuthenticatedHttpRequest) -> HttpResponse:
    """Render the full-screen map dashboard page."""
    from django.contrib import admin as _admin

    from field_data.models import Location, StudyArea, Transect
    from prototype.access import addable_projects, has_model_perm

    context = _admin.site.each_context(request)
    geojson_urls = {
        "locations": reverse("api_v1:location-map"),
        "study_areas": reverse("api_v1:studyarea-map"),
        "transects": reverse("api_v1:transect-map"),
        "landforms": reverse("api_v1:landform-list"),
    }
    context["geojson_urls"] = geojson_urls
    # The edit toolbar is only worth showing to users who could actually
    # save something: a role that may add or change one of the editable
    # layers, and a project they may add to (same rule as the admin's
    # ProjectBasedPermissionMixin.has_add_permission and the write API).
    role_can_edit = any(
        has_model_perm(request.user, action, model)
        for model in (Location, StudyArea, Transect)
        for action in ("add", "change")
    )
    can_edit = request.user.is_superuser or (
        role_can_edit and addable_projects(request.user).exists()
    )
    context["map_config"] = {
        "geojsonUrls": geojson_urls,
        "wmsProxyUrl": reverse("wms_proxy"),
        "canEdit": can_edit,
    }
    # Also exposed as a plain context variable: {% if %} can't reach inside
    # map_config, which is only ever rendered as an opaque JSON blob for JS.
    context["can_edit"] = can_edit
    return render(request, "admin/map_dashboard.html", context)


_WMS_WHITELIST = ["services.bgr.de"]
# A GetFeatureInfo answer is a few kilobytes of GML; anything far larger is
# not what the map asked for.
_WMS_MAX_BYTES = 2 * 1024 * 1024
# Only XML/GML is passed through: the answer is served from this site's
# origin, so an HTML or script response must never reach the browser.
_WMS_CONTENT_TYPES = frozenset(
    {
        "application/vnd.ogc.gml",
        "application/gml+xml",
        "application/xml",
        "text/xml",
    }
)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse redirects: the whitelist checks only the first URL."""

    def redirect_request(  # type: ignore[override]
        self, *_args: object, **_kwargs: object
    ) -> None:
        """Return None, so urllib raises HTTPError instead of following."""
        return


_WMS_OPENER = urllib.request.build_opener(_NoRedirect)


def _is_whitelisted_wms_url(url: str) -> bool:
    """Return True for http(s) URLs on a whitelisted WMS host."""
    parsed = urlparse(url)
    host = parsed.hostname or ""
    return parsed.scheme in ("http", "https") and any(
        host == w or host.endswith("." + w) for w in _WMS_WHITELIST
    )


def _fetch_wms(url: str) -> HttpResponse:
    """Fetch *url* and pass the answer on only if it is small XML/GML."""
    try:
        with _WMS_OPENER.open(url, timeout=10) as resp:  # nosec B310 — URL checked by _is_whitelisted_wms_url
            content = resp.read(_WMS_MAX_BYTES + 1)
            content_type = resp.headers.get("Content-Type", "text/xml")
    except (urllib.error.URLError, OSError):
        return HttpResponse("", status=502)
    media_type = content_type.split(";", 1)[0].strip().lower()
    if len(content) > _WMS_MAX_BYTES or media_type not in _WMS_CONTENT_TYPES:
        return HttpResponse("", status=502)
    response = HttpResponse(content, content_type=content_type)
    response["X-Content-Type-Options"] = "nosniff"
    return response


@require_GET
def wms_proxy(request: HttpRequest) -> HttpResponse:
    """Server-side proxy for WMS GetFeatureInfo to avoid browser CORS restrictions.

    Fetches only whitelisted hosts, follows no redirects, and passes on only
    small XML/GML answers (see _fetch_wms); anything else is 403 or 502.
    """
    url = request.GET.get("url", "")
    if not _is_whitelisted_wms_url(url):
        return HttpResponse("Forbidden", status=403)
    return _fetch_wms(url)


def dashboard_callback(request: HttpRequest | None, context: dict) -> dict:
    """Populate the Unfold dashboard context with stats and navigation."""
    try:
        period_days = int(request.GET.get("period", 30)) if request else 30
    except (ValueError, TypeError):
        period_days = 30
    if period_days not in {p["days"] for p in _PERIOD_OPTIONS}:
        period_days = 30

    context.update(
        stat_data(period_days, user=request.user if request else None)
    )
    context["filters"] = [
        {
            "title": _(p["label"]),
            "link": f"?period={p['days']}",
            "active": period_days == p["days"],
        }
        for p in _PERIOD_OPTIONS
    ]
    return context


def _scope(
    queryset: QuerySet, project_lookup: str, project_ids: QuerySet | None
) -> QuerySet:
    """Restrict *queryset* to accessible projects, unless *project_ids* is None (unscoped)."""
    if project_ids is None:
        return queryset
    return queryset.filter(**{f"{project_lookup}__in": project_ids})


def _pct(count: int, total: int) -> float:
    """Return count as a percentage of total, or 0 when total is empty."""
    return round(count / total * 100, 2) if total > 0 else 0


def _footer(count: int, total: int, period_days: int) -> str:
    """Return the "+N% last M days" (or "No new entries") footer HTML for a stat tile."""
    if count == 0:
        return mark_safe(  # nosec B308 — pure static literal, no user input
            '<span class="text-gray-500 dark:text-gray-400">No new entries</span>'
        )
    pct = _pct(count, total)
    color = (
        "text-green-700 dark:text-green-400"
        if pct > 0
        else "text-red-600 dark:text-red-400"
    )
    sign = "+" if pct > 0 else ""
    return format_html(
        '<strong class="{} font-semibold">{}{}</strong>&nbsp; last {} days',
        color,
        sign,
        intcomma(pct),
        period_days,
    )


def _total_and_period(
    queryset: QuerySet, since: datetime, now: datetime
) -> tuple[int, int]:
    """Return (total count, count in [since, now)) in a single query."""
    result = queryset.aggregate(
        total=Count("id"),
        period=Count(
            "id", filter=Q(created_at__gte=since, created_at__lt=now)
        ),
    )
    return result["total"], result["period"]


def _scoped_location_qs(project_ids: QuerySet | None) -> QuerySet:
    """Locations restricted to accessible projects; literature locations always visible."""
    qs = Location.objects.all()
    if project_ids is not None:
        qs = qs.filter(
            Q(project_id__in=project_ids) | Q(data_source="literature")
        )
    return qs


def _scoped_sample_qs(project_ids: QuerySet | None) -> QuerySet:
    """Samples restricted to accessible projects; literature-location samples always visible."""
    qs = Sample.objects.all()
    if project_ids is not None:
        qs = qs.filter(
            Q(project_id__in=project_ids)
            | Q(location__data_source="literature")
        )
    return qs


def stat_data(period_days: int = 30, user: object = None) -> dict:
    """Compute dashboard statistics for the given time window in days.

    Architecture-review fix (F14): previously ran every query unfiltered,
    so any staff user (even one with zero project permissions) could infer
    the existence/scale of projects and data they can't otherwise see. When
    *user* is set and isn't a superuser, every query below is scoped to
    that user's accessible projects, matching the scoping already applied
    everywhere else in the admin/API (see prototype.access.accessible_projects).
    *user=None* (e.g. dashboard_callback's request=None case) is treated
    like a superuser — unscoped — since there's no user to scope against.
    """
    now = timezone.now()
    since = now - timedelta(days=period_days)
    logger.debug("stat_data called at %s (period=%d days)", now, period_days)

    scoped = user is not None and not getattr(user, "is_superuser", False)
    project_ids = (
        accessible_projects(user).values_list("id", flat=True)
        if scoped
        else None
    )

    # Projects
    project_total, project_period_count = _total_and_period(
        _scope(Project.objects.all(), "id", project_ids), since, now
    )
    logger.debug("Project total: %s", project_total)

    # Locations — literature-sourced locations have no owning project, and
    # (like everywhere else this pattern appears) stay visible regardless.
    location_qs = _scoped_location_qs(project_ids)
    location_total, location_period_count = _total_and_period(
        location_qs, since, now
    )

    # Samples — same literature exception as Location.
    sample_qs = _scoped_sample_qs(project_ids)
    sample_total, sample_period_count = _total_and_period(
        sample_qs, since, now
    )

    # Measurements
    measurement_models = [
        GenericMeasurement,
        GrainSize,
        LuminescenceDating,
        RadiocarbonDating,
    ]
    measurement_totals = [
        _total_and_period(
            _scope(m.objects.all(), "sample__location__project", project_ids),
            since,
            now,
        )
        for m in measurement_models
    ]
    measurements_total = sum(total for total, _period in measurement_totals)
    measurements_period_count = sum(
        period for _total, period in measurement_totals
    )
    generic_total, grain_size_total, luminescence_total, radiocarbon_total = (
        total for total, _period in measurement_totals
    )

    # Location type breakdown
    location_by_type_rows = list(
        location_qs.values("location_type")
        .annotate(n=Count("id"))
        .order_by("-n")
    )
    location_max = max((row["n"] for row in location_by_type_rows), default=1)
    location_breakdown = [
        {
            "label": _LOCATION_TYPE_LABELS.get(
                row["location_type"],
                row["location_type"].replace("_", " ").title(),
            ),
            "n": row["n"],
            "pct": round(row["n"] / location_max * 100),
        }
        for row in location_by_type_rows
    ]
    # Literature locations are visible to all staff regardless of project
    # scoping (see location_qs above) — literature_count intentionally
    # stays unscoped; only internal_count (project-owned data) is.
    literature_count = Location.objects.filter(
        data_source="literature"
    ).count()
    internal_count = _scope(
        Location.objects.filter(data_source="internal"), "project", project_ids
    ).count()

    return {
        "project": [
            {
                "title": "Projects",
                "metric": f"{project_total}",
                "footer": _footer(
                    project_period_count, project_total, period_days
                ),
            },
            {
                "title": "Locations",
                "metric": f"{location_total}",
                "footer": _footer(
                    location_period_count, location_total, period_days
                ),
            },
            {
                "title": "Samples",
                "metric": f"{sample_total}",
                "footer": _footer(
                    sample_period_count, sample_total, period_days
                ),
            },
            {
                "title": "Measurements",
                "metric": f"{measurements_total}",
                "footer": _footer(
                    measurements_period_count,
                    measurements_total,
                    period_days,
                ),
            },
        ],
        "location_breakdown": location_breakdown,
        "literature_count": literature_count,
        "internal_count": internal_count,
        "performance": [
            {
                "title": _("Sedimentological Measurements"),
                "metric": f"{generic_total + grain_size_total}",
                "chart": json.dumps(
                    {
                        "datasets": [
                            {
                                "data": _build_monthly_performance(
                                    [GenericMeasurement, GrainSize],
                                    "sample__location__project",
                                    project_ids,
                                ),
                                "borderColor": "var(--color-primary-700)",
                            },
                        ],
                    },
                ),
            },
            {
                "title": _("Geochronological Measurements"),
                "metric": f"{luminescence_total + radiocarbon_total}",
                "chart": json.dumps(
                    {
                        "datasets": [
                            {
                                "data": _build_monthly_performance(
                                    [LuminescenceDating, RadiocarbonDating],
                                    "sample__location__project",
                                    project_ids,
                                ),
                                "borderColor": "var(--color-primary-300)",
                            },
                        ],
                    },
                ),
            },
            {
                "title": _("Field Samples Collected"),
                "metric": f"{sample_total}",
                "chart": json.dumps(
                    {
                        "datasets": [
                            {
                                "data": _build_monthly_performance(
                                    [Sample], "project", project_ids
                                ),
                                "borderColor": "var(--color-primary-500)",
                            },
                        ],
                    },
                ),
            },
        ],
    }


MONTH_NAMES = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]


def _build_monthly_performance(
    model_classes: list,
    project_lookup: str | None = None,
    project_ids: QuerySet | None = None,
) -> list:
    """Return a list of [month_label, count] pairs for the last 12 months.

    Uses one TruncMonth-grouped query per model instead of one .count() per
    month, so N models cost N queries total instead of 12*N. If
    *project_ids* is set, every model's queryset is additionally filtered
    via *project_lookup* (the field path from that model back to Project,
    e.g. "project" for Sample, "sample__location__project" for
    measurement models) — see stat_data's F14 fix.
    """
    today = now()
    months = [
        (
            (today - relativedelta(months=i)).year,
            (today - relativedelta(months=i)).month,
        )
        for i in range(11, -1, -1)
    ]
    counts = dict.fromkeys(months, 0)
    range_start = make_aware(datetime(months[0][0], months[0][1], 1))

    for model in model_classes:
        qs = model.objects.filter(created_at__gte=range_start)
        if project_ids is not None:
            qs = qs.filter(**{f"{project_lookup}__in": project_ids})
        rows = (
            qs.annotate(month=TruncMonth("created_at"))
            .values("month")
            .annotate(n=Count("id"))
        )
        for row in rows:
            key = (row["month"].year, row["month"].month)
            if key in counts:
                counts[key] += row["n"]

    return [
        [f"{MONTH_NAMES[month - 1]} {year}", counts[(year, month)]]
        for year, month in months
    ]


class _AdminLoginThrottleScope:
    """Stand-in for the view argument of ScopedRateThrottle.allow_request()."""

    throttle_scope = "admin_login"


def throttled_admin_login(request: HttpRequest) -> HttpResponse:
    """Serve the admin login, limiting the login attempts per client address.

    The admin login is a plain Django view, so the REST API's throttles never
    applied to it. Only submitted forms count, not opening the page.
    """
    from django.contrib import admin as _admin

    if request.method == "POST":
        throttle = ScopedRateThrottle()
        if not throttle.allow_request(request, _AdminLoginThrottleScope()):
            response = HttpResponse(
                "Too many login attempts. Try again later.",
                status=429,
                content_type="text/plain",
            )
            wait = throttle.wait()
            if wait is not None:
                response["Retry-After"] = str(math.ceil(wait))
            return response
    return _admin.site.login(request)


def permission_denied(
    request: HttpRequest, exception: Exception | None = None
) -> HttpResponse:
    """Render the 403 page inside the admin layout (handler403, #245).

    Django's default handler answers with a bare "403 Forbidden". This one
    keeps the sidebar and offers a way back, and says what the permission
    model expects: a role group and membership of the project.
    """
    from django.contrib import admin as _admin

    context = dict(_admin.site.each_context(request))
    context["exception"] = str(exception) if exception else ""
    return render(request, "403.html", context, status=403)
