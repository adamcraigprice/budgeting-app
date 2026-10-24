from django.apps import AppConfig


class PlaidSyncConfig(AppConfig):
    name = "apps.plaid_sync"
    label = "plaid_sync"
    verbose_name = "Plaid"

    def ready(self):
        from . import cron  # noqa: F401  (registers the daily jobs)
