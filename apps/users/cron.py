"""Daily cron job for sign-up approval (registered in UsersConfig.ready())."""

from apps.core.cron import register_global

from . import services


@register_global("purge_stale_pending", atomic=False)
def purge_stale_pending(budget):
    """Deletes accounts still pending 14 days after sign-up. Pending accounts are inactive,
    so the per-user jobs never see them: this runs once, committing each delete."""
    services.purge_stale_pending(budget)
