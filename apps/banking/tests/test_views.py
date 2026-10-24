from datetime import date
from decimal import Decimal

import pytest
from django.urls import reverse

from apps.banking import services
from apps.banking.models import Account, BalanceSnapshot
from apps.core.audit import Actor


@pytest.fixture
def account(alice):
    return services.create_account(
        Actor.for_user(alice),
        name="Everyday chequing",
        type="chequing",
        opening_balance=Decimal("1200.00"),
        balance_date=date(2026, 10, 1),
    )


def test_list_shows_only_my_active_accounts(client, alice, bob, account):
    services.create_account(Actor.for_user(bob), name="Bob savings", type="savings")
    archived = services.create_account(Actor.for_user(alice), name="Old card", type="credit_card")
    services.set_archived(Actor.for_user(alice), archived, True)
    client.force_login(alice)

    page = client.get(reverse("account_list")).content.decode()
    assert "Everyday chequing" in page and "1,200.00 CAD" in page
    assert "Bob savings" not in page and "Old card" not in page
    assert "Show archived accounts (1)" in page

    page = client.get(reverse("account_list") + "?archived=1").content.decode()
    assert "Old card" in page and "Bob savings" not in page


def test_list_requires_login(client):
    response = client.get(reverse("account_list"))
    assert response.status_code == 302


def test_create_with_opening_balance(client, alice):
    client.force_login(alice)
    response = client.post(
        reverse("account_create"),
        {
            "name": "Visa",
            "type": "credit_card",
            "currency": "CAD",
            "last4": "4321",
            "include_in_net_worth": "on",
            "opening_balance": "450.00",
            "balance_date": "2026-10-20",
        },
    )
    account = Account.objects.get(user=alice)
    assert response.status_code == 302 and response.url == account.get_absolute_url()
    assert (account.name, account.last4, account.is_debt) == ("Visa", "4321", True)
    assert account.balances.get().balance == Decimal("450.00")
    page = client.get(account.get_absolute_url()).content.decode()
    assert "450.00 CAD owed" in page


def test_create_rejects_a_full_card_number(client, alice):
    client.force_login(alice)
    response = client.post(
        reverse("account_create"),
        {"name": "Visa 4520123456789012", "type": "credit_card", "currency": "CAD"},
    )
    assert response.status_code == 200
    assert "account or card numbers" in response.content.decode()
    assert not Account.objects.exists()


def test_edit(client, alice, account):
    client.force_login(alice)
    response = client.post(
        reverse("account_update", args=[account.pk]),
        {"name": "Main chequing", "type": "chequing", "currency": "CAD", "notes": "Payroll"},
    )
    assert response.status_code == 302
    account.refresh_from_db()
    assert (account.name, account.notes, account.include_in_net_worth) == (
        "Main chequing",
        "Payroll",
        False,
    )


def test_edit_cannot_change_currency_with_balances(client, alice, account):
    client.force_login(alice)
    response = client.post(
        reverse("account_update", args=[account.pk]),
        {"name": "Everyday chequing", "type": "chequing", "currency": "USD"},
    )
    assert response.status_code == 200
    assert "can&#x27;t change" in response.content.decode()
    account.refresh_from_db()
    assert account.currency == "CAD"


def test_edit_keeps_a_plaid_accounts_currency(client, alice):
    account = Account.objects.create(user=alice, name="Linked", type="chequing", source="plaid")
    client.force_login(alice)
    url = reverse("account_update", args=[account.pk])
    assert "Set by Plaid." in client.get(url).content.decode()
    response = client.post(url, {"name": "Renamed", "type": "savings", "currency": "USD"})
    assert response.status_code == 302
    account.refresh_from_db()
    assert (account.name, account.type, account.currency) == ("Renamed", "savings", "CAD")


def test_plaid_accounts_show_their_link(client, alice):
    Account.objects.create(user=alice, name="Gone", type="chequing", source="plaid")
    client.force_login(alice)
    page = client.get(reverse("account_list")).content.decode()
    assert "Plaid, disconnected" in page


def test_archive_then_restore(client, alice, account):
    client.force_login(alice)
    url = reverse("account_archive", args=[account.pk])
    assert "Archive Everyday chequing?" in client.get(url).content.decode()
    assert client.post(url).url == reverse("account_list")
    account.refresh_from_db()
    assert account.archived
    assert client.post(url).url == account.get_absolute_url()
    account.refresh_from_db()
    assert not account.archived


def test_update_balance(client, alice, account):
    client.force_login(alice)
    url = reverse("balance_create", args=[account.pk])
    client.post(url, {"date": "2026-10-01", "balance": "1300.00"})
    client.post(url, {"date": "2026-10-15", "balance": "-25.10"})
    balances = {b.date.day: b.balance for b in account.balances.all()}
    assert balances == {1: Decimal("1300.00"), 15: Decimal("-25.10")}
    page = client.get(account.get_absolute_url()).content.decode()
    assert page.index("2026") < page.index("-25.10") < page.index("1,300.00")


def test_delete_balance(client, alice, account):
    client.force_login(alice)
    snapshot = account.balances.get()
    url = reverse("balance_delete", args=[snapshot.pk])
    assert client.post(url).url == account.get_absolute_url()
    assert not BalanceSnapshot.objects.exists()


def test_another_user_cannot_add_a_balance(client, bob, account):
    client.force_login(bob)
    url = reverse("balance_create", args=[account.pk])
    assert client.post(url, {"date": "2026-10-02", "balance": "1"}).status_code == 404
    assert account.balances.count() == 1
