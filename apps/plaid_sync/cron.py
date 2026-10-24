"""Daily cron jobs for Plaid (registered in PlaidSyncConfig.ready())."""

from datetime import timedelta

from django.utils import timezone

from apps.core.audit import Actor
from apps.core.cron import register

from . import sync, webhooks

# Vercel's daily cron fires anywhere within its hour, so yesterday's sync can be a little under
# 24 hours old. Half a day keeps every run from skipping items the last one synced.
CRON_STALE_AFTER = timedelta(hours=12)


# Not atomic: sync commits each page, so a run cut short keeps what it saved.
@register("plaid_sync", atomic=False)
def plaid_sync(user, budget):
    """Syncs the user's items not synced in 12 hours (or asked for by a webhook) while the
    budget lasts, then purges webhook events older than 90 days."""
    actor = Actor.system()
    sync.sync_stale(actor, user, budget, after=CRON_STALE_AFTER)
    webhooks.purge_events(actor, user, timezone.now() - webhooks.KEEP_EVENTS)
