"""URL configuration for prototype project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/4.2/topics/http/urls/

Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.admin.views.decorators import staff_member_required
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from geodata.api_views import landform_tile
from prototype.api_router import router
from prototype.api_views import ThrottledObtainAuthToken
from prototype.protected_media import protected_media_view
from prototype.views import map_dashboard, throttled_admin_login, wms_proxy

# A styled 403 inside the admin layout instead of Django's bare page (#245).
handler403 = "prototype.views.permission_denied"

urlpatterns = [
    path("map/", staff_member_required(map_dashboard), name="map_dashboard"),
    # Protected uploads (backups, field photos, raw data, rasters): the only
    # way they reach a browser. See prototype/protected_media.py.
    path(
        "files/<path:name>",
        staff_member_required(protected_media_view),
        name="protected_media",
    ),
    path(
        "api/wms-proxy",
        staff_member_required(wms_proxy),
        name="wms_proxy",
    ),
    path(
        "api/v1/landforms/tiles/<int:z>/<int:x>/<int:y>.mvt",
        landform_tile,
        name="landform-tile",
    ),
    # REST API v1
    path("api/v1/", include((router.urls, "api_v1"))),
    path("api/v1/schema/", SpectacularAPIView.as_view(), name="schema"),
    path(
        "api/v1/schema/swagger-ui/",
        SpectacularSwaggerView.as_view(url_name="schema"),
        name="swagger-ui",
    ),
    path(
        "api/v1/token-auth/",
        ThrottledObtainAuthToken.as_view(),
        name="api_token_auth",
    ),
    # Before admin.site.urls, whose own login view has no rate limit.
    path("login/", throttled_admin_login),
    path("", admin.site.urls),
    path("api-auth/", include("rest_framework.urls")),
]

if settings.DEBUG:
    urlpatterns += static(
        settings.MEDIA_URL,
        document_root=settings.MEDIA_ROOT,
    )

admin.site.site_header = "CGDB Administration"
admin.site.site_title = "CGDB Administration"
admin.site.index_title = "CGDB Administration"
