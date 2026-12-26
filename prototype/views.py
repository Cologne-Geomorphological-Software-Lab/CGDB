"""Views for the prototype app: the map page, the WMS proxy and the admin login."""

from __future__ import annotations

import logging
import math
import urllib.error
import urllib.request
from typing import TYPE_CHECKING
from urllib.parse import urlparse

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_GET
from rest_framework.throttling import ScopedRateThrottle

from prototype.login_artwork import MAJOR_VERSION, current_artwork

if TYPE_CHECKING:
    from prototype.mixins import AuthenticatedHttpRequest

logger = logging.getLogger(__name__)


def map_dashboard(request: AuthenticatedHttpRequest) -> HttpResponse:
    """Render the full-screen map dashboard page."""
    from django.contrib import admin as _admin

    from field_data.models import Location, StudyArea, Transect
    from prototype.access import addable_projects, has_model_perm

    context = _admin.site.each_context(request)
    # Unfold's header shows the title; without one it greets the user.
    context["title"] = "Map"
    geojson_urls = {
        "locations": reverse("api_v1:location-map"),
        "study_areas": reverse("api_v1:studyarea-map"),
        "transects": reverse("api_v1:transect-map"),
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
    return _admin.site.login(
        request,
        extra_context={
            "login_artwork": current_artwork(),
            "cgdb_major_version": MAJOR_VERSION,
        },
    )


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
