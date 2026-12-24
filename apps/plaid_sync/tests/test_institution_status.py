"""Bank-wide outages: for an item Plaid isn't updating, how Plaid's updates from its bank are
going for everyone (/institutions/get_by_id), looked up at most once a day per institution and
said in the banner."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.core.audit import Actor
from apps.core.timebudget import TimeBudget
from apps.plaid_sync import client, sync
from apps.plaid_sync.models import PlaidItem

from .conftest import make_credentials, make_item

pytestmark = pytest.mark.django_db

NOW = timezone.now()
HOUR = timedelta(hours=1)
DAY = timedelta(days=1)
FAILING = client.UpdateStatus(
    transactions_succeeded_at=NOW - 5 * DAY, transactions_failed_at=NOW - HOUR
)
UPDATING = client.UpdateStatus(transactions_succeeded_at=NOW - HOUR)
OUTAGE = client.InstitutionStatus(
    success=Decimal("0.42"), status="DEGRADED", refresh_interval="DELAYED"
)


def item_with(user, n=1, institution_id="ins_43", **fields):
    credentials = make_credentials(user) if n == 1 else user.plaidcredentials_set.get()
    item = make_item(credentials, n)
    PlaidItem.objects.filter(pk=item.pk).update(institution_id=institution_id, **fields)
    item.refresh_from_db()
    return item


def run_sync(user, item):
    return sync.sync_item(Actor.for_user(user), item, TimeBudget(60))


@pytest.fixture
def signed_in(client, alice):
    client.force_login(alice)
    return client


# --- Which reports count as a bank-wide problem ---


@pytest.mark.parametrize(
    "fields, expected",
    [
        ({}, False),
        ({"institution_update_success": Decimal("0.86")}, False),
        ({"institution_update_success": Decimal("0.79")}, True),
        ({"institution_update_status": "HEALTHY"}, False),
        ({"institution_update_status": "DEGRADED"}, True),
        ({"institution_update_status": "DOWN"}, True),
        ({"institution_refresh_interval": "NORMAL"}, False),
        ({"institution_refresh_interval": "DELAYED"}, True),
        ({"institution_refresh_interval": "STOPPED"}, True),
    ],
)
def test_institution_failing(alice, fields, expected):
    item = item_with(alice, institution_checked_at=NOW - HOUR, **fields)
    assert item.institution_failing is expected


def test_an_old_report_isnt_shown(alice):
    item = item_with(
        alice, institution_checked_at=NOW - 3 * DAY, institution_update_success=Decimal("0.1")
    )
    assert not item.institution_failing


def test_never_checked_isnt_failing(alice):
    assert not item_with(alice, institution_update_status="DOWN").institution_failing


# --- Sync looks the bank up for a not-updating item, once a day per institution ---


def test_sync_looks_up_the_bank_of_an_item_that_isnt_updating(alice, fake_plaid):
    item = item_with(alice)
    fake_plaid.update_status = FAILING
    fake_plaid.institution_status = OUTAGE
    assert not run_sync(alice, item).error
    assert fake_plaid.institution_status_calls == [(item.credentials.client_id, "ins_43")]
    item.refresh_from_db()
    assert item.institution_checked_at is not None
    assert item.institution_update_success == Decimal("0.42")
    assert item.institution_update_status == "DEGRADED"
    assert item.institution_refresh_interval == "DELAYED"
    assert item.institution_failing


def test_no_lookup_for_an_item_thats_updating(alice, fake_plaid):
    item = item_with(alice)
    fake_plaid.update_status = UPDATING
    run_sync(alice, item)
    assert fake_plaid.institution_status_calls == []


def test_no_lookup_without_an_institution_id(alice, fake_plaid):
    item = item_with(alice, institution_id="")
    fake_plaid.update_status = FAILING
    run_sync(alice, item)
    assert fake_plaid.institution_status_calls == []


def test_once_a_day_per_institution_and_saved_on_each_item_there(alice, fake_plaid):
    first = item_with(alice)
    second = item_with(alice, 2)
    other_bank = item_with(alice, 3, institution_id="ins_99")
    fake_plaid.update_status = FAILING
    fake_plaid.institution_status = OUTAGE
    run_sync(alice, first)
    run_sync(alice, second)
    run_sync(alice, first)
    assert fake_plaid.institution_status_calls == [(first.credentials.client_id, "ins_43")]
    second.refresh_from_db()
    assert second.institution_update_success == Decimal("0.42") and second.institution_failing
    other_bank.refresh_from_db()
    assert other_bank.institution_checked_at is None
    # A day later, it's looked up again.
    PlaidItem.objects.filter(institution_id="ins_43").update(
        institution_checked_at=NOW - DAY - HOUR
    )
    run_sync(alice, second)
    assert len(fake_plaid.institution_status_calls) == 2


def test_another_users_check_doesnt_count(alice, bob, fake_plaid):
    item_with(bob, institution_checked_at=NOW - HOUR)
    item = item_with(alice)
    fake_plaid.update_status = FAILING
    run_sync(alice, item)
    assert len(fake_plaid.institution_status_calls) == 1


def test_unreachable_tries_again_next_sync(alice, fake_plaid):
    item = item_with(alice)
    fake_plaid.update_status = FAILING
    fake_plaid.institution_status = client.Unreachable()
    result = run_sync(alice, item)
    assert not result.error and result.caught_up
    item.refresh_from_db()
    assert item.institution_checked_at is None
    run_sync(alice, item)
    assert len(fake_plaid.institution_status_calls) == 2


def test_a_refusal_counts_as_the_days_check(alice, fake_plaid):
    item = item_with(alice, institution_checked_at=NOW - 2 * DAY, institution_update_status="DOWN")
    fake_plaid.update_status = FAILING
    fake_plaid.institution_status = client.PlaidError("INVALID_INPUT", "INVALID_INSTITUTION")
    assert not run_sync(alice, item).error
    item.refresh_from_db()
    assert item.institution_checked_at > NOW - HOUR
    assert item.institution_update_status == "" and not item.institution_failing
    run_sync(alice, item)
    assert len(fake_plaid.institution_status_calls) == 1


# --- The banner ---


def banner(response):
    html = response.content.decode()
    start = html.find('aria-label="Banks Plaid isn&#x27;t updating"')
    if start < 0:
        start = html.find('aria-label="Banks Plaid isn\'t updating"')
    return "" if start < 0 else html[start : html.find("</section>", start)]


def test_banner_says_when_plaid_reports_a_bank_wide_problem(signed_in, alice):
    item_with(
        alice,
        transactions_update_failed_at=NOW - HOUR,
        institution_checked_at=NOW - HOUR,
        institution_update_success=Decimal("0.42"),
    )
    shown = banner(signed_in.get(reverse("account_list")))
    assert "only 42% of its updates from this bank are succeeding for everyone" in shown
    assert "not your login" in shown
    assert "https://dashboard.plaid.com/activity/debugger" in shown
    html = signed_in.get(reverse("plaid_connections")).content.decode()
    assert "only 42% of its updates" in html


def test_banner_names_plaids_status_without_a_rate(signed_in, alice):
    item_with(
        alice,
        transactions_update_failed_at=NOW - HOUR,
        institution_checked_at=NOW - HOUR,
        institution_update_status="DOWN",
    )
    shown = banner(signed_in.get(reverse("account_list")))
    assert "its updates from this bank are down for everyone" in shown


def test_banner_without_a_bank_wide_problem(signed_in, alice):
    item_with(
        alice,
        transactions_update_failed_at=NOW - HOUR,
        institution_checked_at=NOW - HOUR,
        institution_update_success=Decimal("0.95"),
    )
    shown = banner(signed_in.get(reverse("account_list")))
    assert "Plaid hasn" in shown and "for everyone" not in shown
    assert "usually on Plaid" in shown
