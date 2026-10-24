from datetime import date
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.banking.models import Account
from apps.plaid_sync import client
from apps.plaid_sync.models import ItemStatus
from apps.transactions.models import Transaction

from .conftest import make_credentials, make_item, sync_page, synced

pytestmark = pytest.mark.django_db


@pytest.fixture
def signed_in(client, alice):
    client.force_login(alice)
    return client


@pytest.fixture
def item(alice):
    item = make_item(make_credentials(alice))
    Account.objects.create(
        user=alice,
        name="Chequing",
        type="chequing",
        currency="CAD",
        source="plaid",
        plaid_item=item,
        plaid_account_id="acc-chq",
    )
    return item


def test_connections_page_offers_sync_now_and_says_when(signed_in, item):
    html = signed_in.get(reverse("plaid_connections")).content.decode()
    assert reverse("plaid_item_sync", args=[item.pk]) in html
    assert "Not synced yet." in html
    item.last_synced_at = timezone.now()
    item.status = ItemStatus.LOGIN_REQUIRED
    item.save()
    html = signed_in.get(reverse("plaid_connections")).content.decode()
    assert "Last synced" in html
    assert "older history" in html  # sync_pending is still true
    assert "Login required" in html


def test_sync_now_confirm_page_calls_nothing(signed_in, item, fake_plaid):
    response = signed_in.get(reverse("plaid_item_sync", args=[item.pk]))
    assert response.status_code == 200
    assert b"Sync now" in response.content
    assert fake_plaid.sync_calls == []


def test_sync_now(signed_in, item, fake_plaid):
    fake_plaid.sync_pages = [sync_page(added=[synced("a"), synced("b")])]
    response = signed_in.post(reverse("plaid_item_sync", args=[item.pk]), follow=True)
    assert response.redirect_chain[-1][0] == reverse("plaid_connections")
    assert "Bank 1: 2 new transactions." in response.content.decode()
    assert Transaction.objects.filter(user=item.user).count() == 2


def test_sync_now_reports_plaids_error_code_only(signed_in, item, fake_plaid):
    fake_plaid.sync_pages = [client.PlaidError("ITEM_ERROR", "ITEM_LOGIN_REQUIRED")]
    response = signed_in.post(reverse("plaid_item_sync", args=[item.pk]), follow=True)
    html = response.content.decode()
    assert "log in to this bank again (ITEM_LOGIN_REQUIRED)" in html
    assert 'class="message error"' in html


def test_sync_now_says_when_its_not_finished(signed_in, item, fake_plaid, monkeypatch):
    monkeypatch.setattr("apps.plaid_sync.sync.SYNC_NOW_SECONDS", 0)
    response = signed_in.post(reverse("plaid_item_sync", args=[item.pk]), follow=True)
    assert "sync again to continue" in response.content.decode()


def test_another_users_item_is_404_and_reaches_no_plaid(client, bob, item, fake_plaid):
    client.force_login(bob)
    assert client.post(reverse("plaid_item_sync", args=[item.pk])).status_code == 404
    assert fake_plaid.sync_calls == []


def test_stale_sync_answers_a_notice_when_something_changed(signed_in, item, fake_plaid):
    fake_plaid.sync_pages = [sync_page(added=[synced()])]
    response = signed_in.post(
        reverse("plaid_sync_stale"),
        headers={"HX-Request": "true", "HX-Current-URL": "http://testserver/?month=2026-10"},
    )
    html = response.content.decode()
    assert "Bank 1: 1 new transaction." in html
    assert 'href="/?month=2026-10"' in html


def test_stale_sync_answers_nothing_when_nothing_changed(signed_in, item, fake_plaid):
    item.last_synced_at = timezone.now()
    item.sync_pending = False
    item.save()
    response = signed_in.post(reverse("plaid_sync_stale"), headers={"HX-Request": "true"})
    assert response.status_code == 200
    assert response.content.strip() == b""
    assert fake_plaid.sync_calls == []


def test_stale_sync_shows_errors(signed_in, item, fake_plaid):
    fake_plaid.sync_pages = [client.Unreachable()]
    html = signed_in.post(reverse("plaid_sync_stale")).content.decode()
    assert "Couldn&#x27;t reach Plaid" in html
    assert "Refresh" not in html


def test_stale_sync_is_post_only(signed_in, item, fake_plaid):
    assert signed_in.get(reverse("plaid_sync_stale")).status_code == 405
    assert fake_plaid.sync_calls == []


def test_stale_sync_only_touches_your_own_items(client, bob, item, fake_plaid):
    client.force_login(bob)
    assert client.post(reverse("plaid_sync_stale")).content.strip() == b""
    assert fake_plaid.sync_calls == []


def test_dashboard_asks_for_a_stale_sync_only_with_linked_banks(signed_in, alice):
    url = reverse("plaid_sync_stale")
    assert url not in signed_in.get(reverse("home")).content.decode()
    make_item(make_credentials(alice))
    html = signed_in.get(reverse("home")).content.decode()
    assert f'hx-post="{url}"' in html
    assert 'hx-trigger="load"' in html


def test_pending_rows_are_marked_in_the_list_and_detail(signed_in, alice, item):
    row = Transaction.objects.create(
        user=alice,
        account=Account.objects.get(plaid_item=item),
        date=date(2026, 10, 20),
        amount=Decimal("-4.50"),
        currency="CAD",
        merchant_name="Starbucks",
        kind="expense",
        source="plaid",
        plaid_transaction_id="txn-1",
        pending=True,
    )
    assert "Pending" in signed_in.get(reverse("transaction_list")).content.decode()
    detail = signed_in.get(row.get_absolute_url()).content.decode()
    assert "Pending" in detail and "synced from your bank" in detail
