"""Plaid's cached /accounts/get balances are saved under the date Plaid last updated the item,
never as today's while the item is failing; an older balance never replaces a newer snapshot or
a hand-entered one (ISSUE-2)."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.banking import services as banking_services
from apps.banking.models import BalanceSnapshot, Source
from apps.core.audit import Actor
from apps.core.timebudget import TimeBudget
from apps.plaid_sync import balances, client, sync
from apps.plaid_sync.models import PlaidItem

from .conftest import make_credentials, make_item, plaid_account
from .test_investments import linked

pytestmark = pytest.mark.django_db

NOW = timezone.now()
HOUR = timedelta(hours=1)
DAY = timedelta(days=1)
STALE = NOW - 18 * DAY


def local(moment):
    return timezone.localdate(moment)


@pytest.fixture
def item(alice):
    return make_item(make_credentials(alice))


@pytest.fixture
def chequing(item):
    return linked(item, "acc-chq", "chequing")


def failing(fake_plaid, balance="19724.64"):
    """Plaid answers 200 with an 18-day-old balance; /item/get shows the failures."""
    fake_plaid.accounts = [plaid_account("acc-chq", current=Decimal(balance))]
    fake_plaid.update_status = client.UpdateStatus(
        transactions_succeeded_at=STALE, transactions_failed_at=NOW - HOUR
    )


def run(item):
    return sync.sync_item(Actor.for_user(item.user), item, TimeBudget(60))


def snapshots(account):
    return list(
        BalanceSnapshot.objects.filter(account=account)
        .order_by("date")
        .values_list("date", "balance", "source")
    )


def manual(account, date, balance):
    return banking_services.record_balance(
        Actor.for_user(account.user), account, date, Decimal(balance)
    )


def test_failing_item_saves_the_balance_under_plaids_last_update(fake_plaid, item, chequing):
    failing(fake_plaid)
    assert run(item).balances == 1
    assert snapshots(chequing) == [(local(STALE), Decimal("19724.64"), Source.PLAID)]
    # Syncing again while it still fails doesn't add a row for today.
    assert run(item).balances == 1
    assert snapshots(chequing) == [(local(STALE), Decimal("19724.64"), Source.PLAID)]


def test_recovered_item_saves_todays_balance(fake_plaid, item, chequing):
    failing(fake_plaid)
    run(item)
    fake_plaid.accounts = [plaid_account("acc-chq", current=Decimal("20500.00"))]
    fake_plaid.update_status = client.UpdateStatus(transactions_succeeded_at=NOW)
    run(item)
    assert snapshots(chequing) == [
        (local(STALE), Decimal("19724.64"), Source.PLAID),
        (local(NOW), Decimal("20500.00"), Source.PLAID),
    ]


def test_a_balance_older_than_the_newest_snapshot_is_skipped(fake_plaid, item, chequing):
    yesterday = timezone.localdate() - DAY
    BalanceSnapshot.objects.create(
        user=item.user,
        account=chequing,
        date=yesterday,
        balance=Decimal("100.00"),
        currency="CAD",
        source=Source.PLAID,
    )
    failing(fake_plaid)
    assert run(item).balances == 0
    assert snapshots(chequing) == [(yesterday, Decimal("100.00"), Source.PLAID)]


def test_a_later_plaid_answer_for_the_same_day_replaces_plaids_snapshot(fake_plaid, item, chequing):
    failing(fake_plaid)
    run(item)
    failing(fake_plaid, balance="19800.00")
    run(item)
    assert snapshots(chequing) == [(local(STALE), Decimal("19800.00"), Source.PLAID)]


def test_a_hand_entered_balance_for_today_survives_a_failing_item(fake_plaid, item, chequing):
    today = timezone.localdate()
    manual(chequing, today, "21000.00")
    failing(fake_plaid)
    assert run(item).balances == 0
    assert snapshots(chequing) == [(today, Decimal("21000.00"), Source.MANUAL)]


def test_a_hand_entered_balance_entered_after_plaids_update_is_kept(fake_plaid, item, chequing):
    manual(chequing, local(STALE), "21000.00")
    failing(fake_plaid)
    assert run(item).balances == 0
    assert snapshots(chequing) == [(local(STALE), Decimal("21000.00"), Source.MANUAL)]


def test_plaids_newer_update_replaces_a_hand_entered_balance_for_that_day(
    fake_plaid, item, chequing
):
    entered = manual(chequing, local(NOW - HOUR), "21000.00")
    BalanceSnapshot.objects.filter(pk=entered.pk).update(updated_at=NOW - 2 * HOUR)
    fake_plaid.accounts = [plaid_account("acc-chq", current=Decimal("20500.00"))]
    fake_plaid.update_status = client.UpdateStatus(transactions_succeeded_at=NOW - HOUR)
    assert run(item).balances == 1
    assert snapshots(chequing) == [(local(NOW - HOUR), Decimal("20500.00"), Source.PLAID)]


def test_no_update_times_yet_means_today_but_never_over_a_hand_entered_one(
    fake_plaid, item, chequing
):
    # A new item: Plaid hasn't reported an update yet (the fake's default).
    fake_plaid.accounts = [plaid_account("acc-chq", current=Decimal("50.00"))]
    run(item)
    today = timezone.localdate()
    assert snapshots(chequing) == [(today, Decimal("50.00"), Source.PLAID)]
    other = make_item(item.credentials, 2)
    savings = linked(other, "acc-sav", "savings")
    manual(savings, today, "75.00")
    fake_plaid.accounts = [plaid_account("acc-sav", current=Decimal("60.00"))]
    assert run(other).balances == 0
    assert snapshots(savings) == [(today, Decimal("75.00"), Source.MANUAL)]


def test_only_failures_reported_dates_the_balance_at_the_link(fake_plaid, item, chequing):
    linked_at = NOW - 10 * DAY
    PlaidItem.objects.filter(pk=item.pk).update(created_at=linked_at)
    item.refresh_from_db()
    fake_plaid.accounts = [plaid_account("acc-chq", current=Decimal("50.00"))]
    fake_plaid.update_status = client.UpdateStatus(transactions_failed_at=NOW - HOUR)
    run(item)
    assert snapshots(chequing) == [(local(linked_at), Decimal("50.00"), Source.PLAID)]


def test_an_investments_only_item_uses_the_investments_update(alice):
    item = make_item(make_credentials(alice))
    PlaidItem.objects.filter(pk=item.pk).update(
        investments_updated_at=NOW - 5 * DAY, investments_update_failed_at=NOW - HOUR
    )
    item.refresh_from_db()
    assert balances.balances_as_of(item) == (local(NOW - 5 * DAY), NOW - 5 * DAY)


@pytest.mark.parametrize(
    "error", [client.Unreachable(), client.PlaidError("ITEM_ERROR", "INTERNAL_SERVER_ERROR")]
)
def test_item_get_failing_dates_by_the_stored_times_not_a_stale_copy(
    fake_plaid, item, chequing, error
):
    # The cron loaded this copy before another sync saved a newer update time.
    PlaidItem.objects.filter(pk=item.pk).update(transactions_updated_at=NOW - 10 * DAY)
    item.refresh_from_db()
    PlaidItem.objects.filter(pk=item.pk).update(transactions_updated_at=NOW - HOUR)
    fake_plaid.accounts = [plaid_account("acc-chq", current=Decimal("50.00"))]
    fake_plaid.update_status = error
    run(item)
    assert snapshots(chequing) == [(local(NOW - HOUR), Decimal("50.00"), Source.PLAID)]
