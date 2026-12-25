"""Django settings for CGDB (Cologne Geomorphological Database).

This configuration supports the following app structure:
- prototype: Core management and organisation models
- field_data: Field campaigns, locations, samples
- analysis: All analytical methods (includes paleobotany, geochronology, sedimentology)
- bibliography: Literature management
- laboratory: Equipment and procedures
- logistics: Storage locations of samples and cores, custody history, orders
- orchestration: Dagster-based data orchestration and maintenance jobs
- geodata: Global classification layers (e.g. Murphy Landform Regions)
- raster_data: Georeferenced raster scene and dataset catalog

For more information on this file, see
https://docs.djangoproject.com/en/4.2/topics/settings/
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from django.templatetags.static import static

from .unfold_settings import UNFOLD as unfold_settings

BASE_DIR = Path(__file__).resolve().parent.parent

# GeoDjango on Windows: point to OSGeo4W if present.
# The add_dll_directory handle must be stored at module level — if it is
# garbage-collected, Python removes OSGeo4W from the DLL search path, which
# causes GDAL's transitive dependencies (PROJ, GEOS, OpenSSL) to go missing
# when the spatialite backend is first loaded during django.setup().
# Storing _gdal_lib keeps the ctypes handle alive so Windows does not unload
# the DLL between settings import and the first real GDAL call in libgdal.py.
_osgeo_bin = Path("C:/OSGeo4W/bin")
_osgeo_dll_handle = (
    None  # keeps add_dll_directory alive for the process lifetime
)
_gdal_lib = (
    None  # keeps CDLL handle alive; prevents dependency re-resolution failure
)
if os.name == "nt" and _osgeo_bin.exists():
    _osgeo_bin_str = str(_osgeo_bin)
    if hasattr(os, "add_dll_directory"):
        _osgeo_dll_handle = os.add_dll_directory(_osgeo_bin_str)
    if _osgeo_bin_str not in os.environ.get("PATH", ""):
        os.environ["PATH"] = (
            _osgeo_bin_str + os.pathsep + os.environ.get("PATH", "")
        )
    GDAL_LIBRARY_PATH = str(_osgeo_bin / "gdal311.dll")
    GEOS_LIBRARY_PATH = str(_osgeo_bin / "geos_c.dll")
    # PROJ reads PROJ_DATA first and falls back to the older PROJ_LIB. Set
    # both, because a PROJ_DATA inherited from another program's environment
    # (rasterio, QGIS) would otherwise win and break every transform from a
    # non-WGS 84 CRS (#249).
    os.environ["PROJ_DATA"] = "C:/OSGeo4W/share/proj"
    os.environ["PROJ_LIB"] = "C:/OSGeo4W/share/proj"
    import ctypes as _ctypes

    _gdal_lib = _ctypes.CDLL(GDAL_LIBRARY_PATH)


# ==============================================================================
# DATABASE CONFIGURATION
# ==============================================================================

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.",
        "NAME": "",
        "USER": "",
        "PASSWORD": "",
        "HOST": "",
        "PORT": "",
    },
}


# ==============================================================================
# APPLICATION DEFINITION
# ==============================================================================

INSTALLED_APPS = [
    # Unfold Admin
    "unfold",
    "unfold.contrib.filters",
    "unfold.contrib.forms",
    "unfold.contrib.inlines",
    "unfold.contrib.import_export",
    "unfold.contrib.guardian",
    # Django Core Apps
    "django.contrib.admin",
    "django.contrib.admindocs",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.gis",
    # Third Party Apps
    "guardian",
    "import_export",
    "django_filters",
    "django_vite",
    "crispy_forms",
    "docs",
    # REST API
    "rest_framework",
    "rest_framework.authtoken",
    "rest_framework_gis",
    "drf_spectacular",
    # CGDB Apps
    "prototype",
    "field_data",
    "analysis",
    "bibliography",
    "laboratory",
    "logistics",
    "orchestration",
    "geodata",
    "raster_data",
]

# ==============================================================================
# MIDDLEWARE CONFIGURATION
# ==============================================================================

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.contrib.admindocs.middleware.XViewMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "prototype.middleware.CurrentUserMiddleware",
]


# ==============================================================================
# AUTHENTICATION & AUTHORIZATION
# ==============================================================================

AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
    "guardian.backends.ObjectPermissionBackend",
]


ANONYMOUS_USER_ID = -1


LOGIN_URL = "login/"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/"


AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]


PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
    "django.contrib.auth.hashers.BCryptSHA256PasswordHasher",
    "django.contrib.auth.hashers.ScryptPasswordHasher",
]


# ==============================================================================
# URL & TEMPLATE CONFIGURATION
# ==============================================================================

ROOT_URLCONF = "prototype.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [os.path.join(BASE_DIR, "templates")],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "prototype.wsgi.application"

# ==============================================================================
# INTERNATIONALIZATION
# ==============================================================================

LANGUAGE_CODE = "en-us"
# Shown times are local; the database stores UTC (USE_TZ). With UTC here
# every date field warned "You are 2 hours ahead of server time" (#212).
TIME_ZONE = "Europe/Berlin"
USE_I18N = True
USE_TZ = True
# ISO 8601 dates and times everywhere: prototype/formats/en/formats.py
# overrides the English locale's "Nov. 4, 2026, 10:51 a.m." (#274).
FORMAT_MODULE_PATH = ["prototype.formats"]


# ==============================================================================
# CACHING
# ==============================================================================

# A database table, so every web server process (and every restart) shares
# the same entries. That matters for the REST API throttle counters
# (REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]): with a per-process cache, the
# login limit applied per process and reset on every restart. The table is
# created by migration prototype 0006. Override in local_settings.py, e.g.
# with Redis, if the server has one.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "cgdb_cache",
    }
}

# ==============================================================================
# LOGGING
# ==============================================================================

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "{levelname} {asctime} {module} {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": "WARNING",
    },
    "loggers": {
        "prototype": {
            "handlers": ["console"],
            "level": "DEBUG",
            "propagate": False,
        },
        "field_data": {
            "handlers": ["console"],
            "level": "DEBUG",
            "propagate": False,
        },
        "analysis": {
            "handlers": ["console"],
            "level": "DEBUG",
            "propagate": False,
        },
        "django": {
            "handlers": ["console"],
            "level": "INFO",
            "propagate": False,
        },
    },
}

# ==============================================================================
# IMPORT / EXPORT
# ==============================================================================

# Model-level gate on the admin's Import and Export views; without these,
# django-import-export offers both to every staff user. Project rules for the
# individual rows are in prototype.mixins.ProjectScopedResourceMixin.
IMPORT_EXPORT_IMPORT_PERMISSION_CODE = "add"
IMPORT_EXPORT_EXPORT_PERMISSION_CODE = "view"

# ==============================================================================
# DJANGO REST FRAMEWORK
# ==============================================================================

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
        "rest_framework.authentication.TokenAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    # JSON only. The browsable HTML API renders a select field with every
    # record for each relation, whatever the user may view. Swagger UI at
    # /api/v1/schema/swagger-ui/ is the interactive interface.
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
    "DEFAULT_FILTER_BACKENDS": [
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
    ],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 50,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "prototype.exceptions.exception_handler",
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": "100/hour",
        "user": "1000/hour",
        # Deliberately much tighter than "anon" — this scope is used only by
        # ThrottledObtainAuthToken (prototype/api_views.py) to slow down
        # credential-stuffing against the login endpoint specifically.
        "login": "10/hour",
        # The admin login form (prototype.views.throttled_admin_login).
        # Higher than "login", because an institute can share one address
        # and successful logins count as well.
        "admin_login": "30/hour",
        # geodata.api_views.landform_tile: each ST_AsMVT query is more
        # expensive than a typical API call, but normal map panning/zooming
        # legitimately requests dozens of tiles per viewport change — wide
        # enough for that, tight enough to bound a scripted tile-scraping flood.
        "landform_tile": "3000/hour",
    },
}

SPECTACULAR_SETTINGS = {
    "TITLE": "CGDB API",
    "DESCRIPTION": "Cologne Geomorphological Database REST API",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    # drf-spectacular defaults SERVE_PERMISSIONS to AllowAny, silently
    # overriding REST_FRAMEWORK's DEFAULT_PERMISSION_CLASSES for the schema
    # and Swagger UI views. Keep it consistent with the rest of the API.
    "SERVE_PERMISSIONS": ["rest_framework.permissions.IsAuthenticated"],
}

# ==============================================================================
# DJANGO EXTENSIONS & THIRD PARTY APPS
# ==============================================================================

# Default primary key field type
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# File Upload Settings
DATA_UPLOAD_MAX_MEMORY_SIZE = 104857600  # 100MB in bytes
FILE_UPLOAD_MAX_MEMORY_SIZE = 104857600  # 100MB in bytes

# Crispy Forms — unfold_crispy is provided by django-unfold (no extra package needed)
CRISPY_ALLOWED_TEMPLATE_PACKS = ["unfold_crispy"]
CRISPY_TEMPLATE_PACK = "unfold_crispy"

# Unfold Admin Interface
UNFOLD = unfold_settings
UNFOLD["STYLES"] = [
    # Before styles.css, which uses the fonts and tokens (#451).
    lambda request: static("css/fonts.css"),
    lambda request: static("css/tokens.css"),
    lambda request: static("css/styles.css"),
    lambda request: static("css/dj_map.css"),
]


# ==============================================================================
# LOCAL SETTINGS OVERRIDE
# ==============================================================================

DEBUG = False
ALLOWED_HOSTS: list[str] = []

# Base directory raster_data.RasterScene.corpus_path must resolve under
# (absolute values only — see RasterScene.clean()). Override in
# local_settings.py if the server's actual raster corpus lives elsewhere.
RASTER_CORPUS_ROOT = Path("/corpus")

# Static files and uploads. These defaults serve a development checkout;
# production sets STATIC_ROOT and MEDIA_ROOT in local_settings.py. static/
# must stay in STATICFILES_DIRS wherever CGDB runs: it holds the logo and
# dj_map.css, which gives GeoDjango's map widget its height. Without it the
# Geometry field of study areas, transects and landforms collapses to a
# bare "Delete all Features" and nothing can be drawn (#253, #212).
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

# Uploaded files that belong to project data or to maintenance runs
# (backups, exports). They are stored here, never under MEDIA_ROOT, and only
# reach a browser through the permission-checked view at /files/ — so they
# stay protected whatever the web server does with /media/. Keep this
# outside every directory a web server serves (MEDIA_ROOT, STATIC_ROOT);
# a system check enforces that. See prototype/protected_media.py.
PROTECTED_MEDIA_ROOT = BASE_DIR / "protected_media"
# How the view hands a permitted file to the client:
#   "django"           – Django streams it (works everywhere, the default)
#   "x-sendfile"       – Apache with mod_xsendfile sends it
#   "x-accel-redirect" – nginx sends it from an `internal` location mapped to
#                        PROTECTED_MEDIA_ROOT at PROTECTED_MEDIA_ACCEL_PREFIX
PROTECTED_MEDIA_SERVER = "django"
PROTECTED_MEDIA_ACCEL_PREFIX = "/protected-media-internal/"

# Number of reverse proxies in front of Django that append the client address
# to X-Forwarded-For. The login and API rate limits count per address. With 0
# the header is ignored and the connecting address counts. Behind a proxy
# that connects over HTTP (nginx or Apache in front of Gunicorn) set it to 1
# in local_settings.py, otherwise all clients share one limit.
API_NUM_PROXIES = 0

try:
    from .local_settings import *  # noqa: F401, F403
except ImportError:
    import logging

    logging.warning("local_settings.py not found; running with locked-down defaults.")

REST_FRAMEWORK["NUM_PROXIES"] = API_NUM_PROXIES

if not globals().get("SECRET_KEY"):
    raise ImproperlyConfigured(
        "SECRET_KEY is not set. Add it to prototype/local_settings.py."
    )

# Unlike SECRET_KEY, Django's own defaults for these are all insecure
# (SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False,
# CSRF_COOKIE_SECURE=False, SECURE_HSTS_SECONDS=0) — a local_settings.py
# that copies local_settings_TEMPLATE.py but skips or deletes this block
# would silently fall back to them with no warning at all in production.
# Only checked when DEBUG=False, so local development (no HTTPS) isn't
# blocked by this.
if not DEBUG:
    _missing_security_settings = [
        name
        for name in (
            "SECURE_SSL_REDIRECT",
            "SESSION_COOKIE_SECURE",
            "CSRF_COOKIE_SECURE",
            "SECURE_HSTS_SECONDS",
        )
        if not globals().get(name)
    ]
    if _missing_security_settings:
        raise ImproperlyConfigured(
            "The following production security settings are missing or "
            f"falsy: {', '.join(_missing_security_settings)}. Set them in "
            "prototype/local_settings.py — see "
            "local_settings_TEMPLATE.py for the expected values."
        )

# ==============================================================================
# FRONTEND BUILD (Vite)
# ==============================================================================

# Explicit env var rather than tying this to DEBUG, which already drives
# unrelated security settings (SECURE_SSL_REDIRECT etc.) — dev mode here
# means "proxy to the Vite dev server", not "Django debug mode".
_vite_dev_mode = os.environ.get("VITE_DEV_MODE", "true" if DEBUG else "false")
DJANGO_VITE = {
    "default": {
        "dev_mode": _vite_dev_mode.lower() == "true",
        "manifest_path": BASE_DIR / "static" / "dist" / ".vite" / "manifest.json",
        "static_url_prefix": "dist",
        # Explicit IPv4 literal, matching frontend/vite.config.js's server.host —
        # the default "localhost" can resolve to the IPv6 loopback only on some
        # machines, leaving the dev server unreachable (or reachable only after
        # a slow Happy-Eyeballs fallback) at this URL.
        "dev_server_host": "127.0.0.1",
    },
}

DOCS_ROOT = os.path.join(BASE_DIR, "docs/_build/html")
DOCS_ACCESS = "public"
