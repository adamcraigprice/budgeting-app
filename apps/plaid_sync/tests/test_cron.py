from datetime import timedelta

import pytest
from django.utils import timezone

from apps.core import cron as core_cron
from apps.core.timebudget import TimeBudget
from apps.plaid_sync import cron
from apps.plaid_sync.models import PlaidItem, WebhookEvent

from .conftest import make_credentials, make_item

pytestmark = pytest.mark.django_db


def test_syncs_items_older_than_half_a_day_and_requested_ones(fake_plaid, alice):
    credentials = make_credentials(alice)
    now = timezone.now()
    old = make_item(credentials, 1)
    fresh = make_item(credentials, 2)
    requested = make_item(credentials, 3)
    PlaidItem.objects.filter(pk=old.pk).update(last_synced_at=now - timedelta(hours=23))
    PlaidItem.objects.filter(pk__in=[fresh.pk, requested.pk]).update(
        last_synced_at=now - timedelta(hours=1)
    )
    PlaidItem.objects.filter(pk__in=[old.pk, fresh.pk, requested.pk]).update(sync_pending=False)
    PlaidItem.objects.filter(pk=requested.pk).update(sync_requested_at=now)
    cron.plaid_sync(alice, TimeBudget(60))
    synced = {call[1] for call in fake_plaid.sync_calls}
    assert synced == {old.access_token, requested.access_token}


def test_purges_old_webhook_events(fake_plaid, alice):
    item = make_item(make_credentials(alice))
    old = WebhookEvent.objects.create(user=alice, item=item, webhook_type="A", webhook_code="B")
    WebhookEvent.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=91))
    WebhookEvent.objects.create(user=alice, item=item, webhook_type="A", webhook_code="C")
    cron.plaid_sync(alice, TimeBudget(60))
    assert list(WebhookEvent.objects.values_list("webhook_code", flat=True)) == ["C"]


def test_a_daily_run_keeps_pages_saved_before_a_later_failure(fake_plaid, alice, monkeypatch):
    """Through run_daily: the job isn't wrapped in one transaction, so the cursor saved by the
    sync survives the purge failing afterwards."""
    item = make_item(make_credentials(alice))

    def broken_purge(*args):
        raise RuntimeError("purge failed")

    monkeypatch.setattr(cron.webhooks, "purge_events", broken_purge)
    result = core_cron.run_daily(TimeBudget(60), {"plaid_sync": cron.plaid_sync})
    assert result.failures == [("plaid_sync", alice.pk)]
    item.refresh_from_db()
    assert item.transactions_cursor == "cursor-0"
    assert item.last_synced_at is not None
