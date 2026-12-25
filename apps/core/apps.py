from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = "apps.core"
    label = "core"

    def ready(self):
        from django.forms import Field

        from . import fx  # noqa: F401 (registers the fx_rates cron job)
        from .form_errors import PLAIN_ERRORS

        # A field takes its messages from every class it's made of; the first one here is Field.
        Field.default_error_messages = {**Field.default_error_messages, **PLAIN_ERRORS}
