"""Django app configuration for the logistics app."""

from django.apps import AppConfig


class LogisticsConfig(AppConfig):
    """App config for storage locations and, later, custody and orders."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "logistics"
    verbose_name = "Logistics"
