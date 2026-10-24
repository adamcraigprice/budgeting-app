from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = "apps.core"
    label = "core"

    def ready(self):
        from . import fx  # noqa: F401 (registers the fx_rates cron job)
