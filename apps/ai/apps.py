from django.apps import AppConfig


class AiConfig(AppConfig):
    name = "apps.ai"
    label = "ai"

    def ready(self):
        from . import cron  # noqa: F401  (registers the daily job)
