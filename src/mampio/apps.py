"""App configuration for mampio."""

from django.apps import AppConfig


class MampioConfig(AppConfig):
    """Django app for shopping lists and recipes. The database label stays shopping."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "mampio"
    label = "shopping"

    def ready(self):
        """Connect the signal handlers."""
        from . import signals  # noqa: F401
