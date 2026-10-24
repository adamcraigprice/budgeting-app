from django.apps import AppConfig


class ImportsConfig(AppConfig):
    name = "apps.imports"
    label = "imports"

    def ready(self):
        from . import cron  # noqa: F401  (registers the daily jobs)
