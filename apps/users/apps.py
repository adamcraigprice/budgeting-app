from django.apps import AppConfig


class UsersConfig(AppConfig):
    name = "apps.users"
    label = "users"

    def ready(self):
        from . import cron, signals  # noqa: F401 (registers the cron job and signal handlers)
