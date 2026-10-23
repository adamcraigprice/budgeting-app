"""Daily cron jobs for imports (registered in ImportsConfig.ready())."""

from datetime import timedelta

from django.utils import timezone

from apps.core.audit import Actor
from apps.core.cron import register

from . import services

STALE_AFTER = timedelta(days=7)


@register("purge_stale_imports")
def purge_stale_imports(user, budget):
    """Discards the user's batches left waiting for review for 7 days, deleting their rows."""
    services.purge_stale_batches(Actor.system(), user, timezone.now() - STALE_AFTER)
