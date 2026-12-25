"""Items Plaid has quietly stopped updating from the bank: /item/get's last successful and
failed updates, saved on each sync, and the warnings that follow from them."""

from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from apps.banking.models import Account
from apps.core.audit import Actor
from apps.core.models import AuditEvent
from apps.core.timebudget import TimeBudget
from apps.plaid_sync import client, sync
from apps.plaid_sync.models import ItemStatus, PlaidItem, not_updating

from .conftest import make_credentials, make_item

pytestmark = pytest.mark.django_db

NOW = timezone.now()
HOUR = timedelta(hours=1)
OK, FAIL = "transactions_updated_at", "transactions_update_failed_at"
DAY = timedelta(days=1)


def item_with(user, n=1, **fields):
    # Plaid answered /item/get just now unless a test says otherwise.
    fields.setdefault("update_status_checked_at", NOW)
    item = make_item(make_credentials(user) if n == 1 else user.plaidcredentials_set.get(), n)
    PlaidItem.objects.filter(pk=item.pk).update(**fields)
    item.refresh_from_db()
    return item


@pytest.fixture
def signed_in(client, alice):
    client.force_login(alice)
    return client


# --- Which items are not updating ---


@pytest.mark.parametrize(
    "fields, expected",
    [
        ({}, False),
        ({"transactions_updated_at": NOW - HOUR}, False),
        ({OK: NOW - HOUR, FAIL: NOW - DAY}, False),
        ({OK: NOW - DAY, FAIL: NOW - HOUR}, True),
        ({"transactions_update_failed_at": NOW - HOUR}, True),
        ({"transactions_updated_at": NOW - 4 * DAY}, True),
        ({"transactions_updated_at": NOW - 2 * DAY}, False),
        ({"transactions_updated_at": NOW - HOUR, "investments_updated_at": NOW - 5 * DAY}, True),
        (
            {
                "transactions_updated_at": NOW - HOUR,
                "investments_updated_at": NOW - DAY,
                "investments_update_failed_at": NOW - HOUR,
            },
            True,
        ),
    ],
)
def test_not_updating_property_and_filter_agree(alice, fields, expected):
    item = item_with(alice, **fields)
    assert item.is_not_updating is expected
    assert PlaidItem.objects.filter(not_updating(), pk=item.pk).exists() is expected


@pytest.mark.parametrize(
    "checked, expected",
    [
        # Plaid last answered 5 days ago and had updated the bank the day before: the app
        # stopped asking (keys no longer valid, the cron down), so it's not Plaid failing.
        (NOW - 5 * DAY, False),
        # Plaid has never answered /item/get: nothing to measure "overdue" from.
        (None, False),
        # Plaid answered just now and its last success is 6 days old: Plaid isn't updating.
        (NOW, True),
    ],
)
def test_overdue_counts_from_plaids_last_answer_not_from_now(alice, checked, expected):
    item = item_with(alice, transactions_updated_at=NOW - 6 * DAY, update_status_checked_at=checked)
    assert item.is_not_updating is expected
    assert PlaidItem.objects.filter(not_updating(), pk=item.pk).exists() is expected


def test_a_failure_plaid_reported_still_counts_after_syncing_stopped(alice):
    item = item_with(
        alice,
        transactions_updated_at=NOW - 7 * DAY,
        transactions_update_failed_at=NOW - 6 * DAY,
        update_status_checked_at=NOW - 6 * DAY,
    )
    assert item.is_not_updating


def test_plaid_updated_at_prefers_transactions(alice):
    item = item_with(alice, investments_updated_at=NOW - HOUR)
    assert item.plaid_updated_at == NOW - HOUR
    item = item_with(alice, 2, transactions_updated_at=NOW - DAY, investments_updated_at=NOW - HOUR)
    assert item.plaid_updated_at == NOW - DAY


# --- Sync saves Plaid's update status ---


def test_sync_saves_plaids_last_updates(alice, fake_plaid):
    item = item_with(alice)
    fake_plaid.update_status = client.UpdateStatus(
        transactions_succeeded_at=NOW - 30 * DAY,
        transactions_failed_at=NOW - HOUR,
        investments_succeeded_at=NOW - 2 * HOUR,
    )
    result = sync.sync_item(Actor.for_user(alice), item, TimeBudget(60))
    assert not result.error
    assert fake_plaid.update_status_calls == [(item.credentials.client_id, item.access_token)]
    item.refresh_from_db()
    assert item.transactions_updated_at == NOW - 30 * DAY
    assert item.transactions_update_failed_at == NOW - HOUR
    assert item.investments_updated_at == NOW - 2 * HOUR
    assert item.investments_update_failed_at is None
    assert NOW < item.update_status_checked_at <= timezone.now()
    assert item.is_not_updating
    # Not updating isn't a sync error: the item stays ok and out of the reconnect banner.
    assert item.status == ItemStatus.OK and item.reconnect_reason == ""


@pytest.mark.parametrize(
    "error", [client.Unreachable(), client.PlaidError("ITEM_ERROR", "INTERNAL_SERVER_ERROR")]
)
def test_item_get_failing_keeps_the_last_known_times_and_the_sync_goes_on(alice, fake_plaid, error):
    item = item_with(alice, transactions_updated_at=NOW - DAY, update_status_checked_at=NOW - HOUR)
    fake_plaid.update_status = error
    result = sync.sync_item(Actor.for_user(alice), item, TimeBudget(60))
    assert not result.error and result.caught_up
    item.refresh_from_db()
    assert item.transactions_updated_at == NOW - DAY
    assert item.update_status_checked_at == NOW - HOUR
    assert item.status == ItemStatus.OK


def test_no_item_get_when_accounts_get_fails(alice, fake_plaid):
    item = item_with(alice)
    fake_plaid.errors["accounts"] = client.Unreachable()
    sync.sync_item(Actor.for_user(alice), item, TimeBudget(60))
    assert fake_plaid.update_status_calls == []


# --- Warnings ---


def banner(response):
    html = response.content.decode()
    start = html.find('aria-label="Banks Plaid isn&#x27;t updating"')
    if start < 0:
        start = html.find('aria-label="Banks Plaid isn\'t updating"')
    return "" if start < 0 else html[start : html.find("</section>", start)]


def test_banner_with_a_way_to_catch_up_and_why(signed_in, alice):
    item_with(alice, transactions_updated_at=NOW - 30 * DAY)
    # Home and the import pages say it themselves (imports/tests/test_coverage.py).
    for url in (reverse("transaction_list"), reverse("account_list"), reverse("plaid_connections")):
        shown = banner(signed_in.get(url))
        assert "Bank 1 hasn&#x27;t updated" in shown or "Bank 1 hasn't updated" in shown
        assert f'href="{reverse("import_upload")}"' in shown
        assert "https://dashboard.plaid.com/activity/debugger" in shown
        assert reverse("plaid_guide") + "#guide-stale" in shown


def test_no_banner_when_the_app_stopped_syncing_an_item(signed_in, alice):
    # Its keys stopped working, so no sync has reached Plaid for 5 days. Plaid had last
    # updated the bank the day before that: the banner mustn't send the user to Plaid.
    item = item_with(
        alice, transactions_updated_at=NOW - 6 * DAY, update_status_checked_at=NOW - 5 * DAY
    )
    item.credentials.__class__.objects.filter(pk=item.credentials_id).update(status="invalid")
    assert banner(signed_in.get(reverse("account_list"))) == ""


def test_no_banner_for_updating_items_other_users_or_signed_out(client, alice, bob):
    item_with(alice, transactions_updated_at=NOW - HOUR)
    item_with(bob, transactions_update_failed_at=NOW - HOUR)
    assert banner(client.get(reverse("account_login"))) == ""
    client.force_login(alice)
    assert banner(client.get(reverse("account_list"))) == ""


def test_an_item_to_reconnect_gets_only_the_reconnect_banner(signed_in, alice):
    item_with(alice, status=ItemStatus.LOGIN_REQUIRED, transactions_update_failed_at=NOW - HOUR)
    html = signed_in.get(reverse("account_list")).content.decode()
    assert banner(signed_in.get(reverse("account_list"))) == ""
    assert "needs you to sign in again" in html


def test_banners_are_one_query_until_a_bank_is_stuck(
    signed_in, alice, django_assert_num_queries, django_assert_max_num_queries
):
    from apps.plaid_sync.context_processors import reconnect_banner

    item_with(alice, status=ItemStatus.LOGIN_REQUIRED)
    second = item_with(alice, 2)
    request = signed_in.get(reverse("home")).wsgi_request
    with django_assert_num_queries(1):
        assert reconnect_banner(request)["not_updating_items"] == []
    PlaidItem.objects.filter(pk=second.pk).update(transactions_update_failed_at=NOW - HOUR)
    with django_assert_max_num_queries(4):
        context = reconnect_banner(request)
    assert [str(item) for item in context["reconnect_items"]] == ["Bank 1"]
    assert [str(item) for item in context["not_updating_items"]] == ["Bank 2"]


def test_connections_page_says_when_plaid_last_updated(signed_in, alice):
    item_with(alice, transactions_updated_at=NOW - 30 * DAY)
    html = signed_in.get(reverse("plaid_connections")).content.decode()
    assert "Plaid last updated this bank on" in html
    assert "Not updating" in html


def test_connections_page_before_plaid_has_said(signed_in, alice):
    item_with(alice)
    html = signed_in.get(reverse("plaid_connections")).content.decode()
    assert "Plaid last updated" not in html and "Not updating" not in html


def test_account_page_says_when_plaid_last_updated(signed_in, alice):
    item = item_with(alice, transactions_updated_at=NOW - 30 * DAY)
    account = Account.objects.create(
        user=alice,
        name="Chequing",
        type="chequing",
        currency="CAD",
        source="plaid",
        plaid_item=item,
        plaid_account_id="acc-chq",
    )
    html = signed_in.get(account.get_absolute_url()).content.decode()
    assert "Plaid last updated" in html and "Not updating" in html


# --- What a sync leaves in the change log, and what it survives (ISSUE-7, ISSUE-8) ---


def test_a_sync_with_nothing_new_adds_nothing_to_the_change_log(alice, fake_plaid):
    item = item_with(alice)
    sync.sync_item(Actor.system(), item, TimeBudget(60))
    events = AuditEvent.objects.for_user(alice).filter(object_type="plaid_sync.plaiditem")
    before = events.count()
    fake_plaid.update_status = client.UpdateStatus(transactions_succeeded_at=NOW - HOUR)
    sync.sync_item(Actor.system(), item, TimeBudget(60))
    item.refresh_from_db()
    assert item.transactions_updated_at == NOW - HOUR  # saved, only not logged
    assert events.count() == before
    # Something the user would care about is still logged.
    fake_plaid.errors["accounts"] = client.PlaidError("ITEM_ERROR", "ITEM_LOGIN_REQUIRED")
    sync.sync_item(Actor.system(), item, TimeBudget(60))
    assert events.latest("created_at").changes == {"status": {"old": "ok", "new": "login_required"}}


def test_an_unreadable_update_time_never_fails_the_sync(alice, fake_plaid):
    item = item_with(alice, transactions_updated_at=NOW - DAY)
    fake_plaid.update_status = ValueError("Invalid isoformat string")
    result = sync.sync_item(Actor.for_user(alice), item, TimeBudget(60))
    assert not result.error and result.caught_up
    item.refresh_from_db()
    assert item.transactions_updated_at == NOW - DAY


def test_one_banks_odd_data_doesnt_stop_the_others(alice, fake_plaid, monkeypatch, caplog):
    first, second = item_with(alice), item_with(alice, 2)
    real = sync.sync_item

    def sync_item(actor, item, budget):
        if item.pk == first.pk:
            raise ValidationError("Balance 1234.56 isn't valid")
        return real(actor, item, budget)

    monkeypatch.setattr(sync, "sync_item", sync_item)
    results = sync.sync_stale(Actor.system(), alice, TimeBudget(60))
    assert {r.item.pk: bool(r.error) for r in results} == {first.pk: True, second.pk: False}
    assert "ValidationError" in caplog.text and "1234.56" not in caplog.text
