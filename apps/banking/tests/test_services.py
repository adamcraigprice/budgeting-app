import json
from datetime import date
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from apps.banking import services
from apps.banking.models import Account, BalanceSnapshot
from apps.core.audit import Actor
from apps.core.models import AuditEvent


def new_account(user, **fields):
    fields = {"name": "Chequing", "type": "chequing", **fields}
    return services.create_account(Actor.for_user(user), **fields)


def test_create_audits_without_the_name(alice):
    account = new_account(alice, name="J. Smith joint", last4="1234", currency="USD")
    assert (account.user, account.currency, account.source) == (alice, "USD", "manual")
    event = AuditEvent.objects.get(object_type="banking.account")
    assert (event.action, event.object_type) == ("create", "banking.account")
    assert event.changes["name"] == {"changed": True}
    assert "Smith" not in json.dumps(event.changes) and "1234" not in json.dumps(event.changes)


def test_opening_balance_creates_the_first_snapshot(alice):
    account = new_account(alice, opening_balance=Decimal("100.50"), balance_date=date(2026, 9, 1))
    snapshot = account.balances.get()
    assert (snapshot.date, snapshot.balance, snapshot.currency) == (
        date(2026, 9, 1),
        Decimal("100.50"),
        "CAD",
    )
    assert new_account(alice, opening_balance=Decimal("1")).balances.get().date == (
        timezone.localdate()
    )


def test_no_opening_balance_means_no_snapshot(alice):
    assert not new_account(alice).balances.exists()


def test_record_balance_replaces_the_same_date(alice):
    account = new_account(alice, currency="USD")
    actor = Actor.for_user(alice)
    services.record_balance(actor, account, date(2026, 10, 1), Decimal("10"))
    services.record_balance(actor, account, date(2026, 10, 1), Decimal("20"))
    services.record_balance(actor, account, date(2026, 10, 2), Decimal("30"))
    balances = {b.date.day: (b.balance, b.currency) for b in account.balances.all()}
    assert balances == {1: (Decimal("20"), "USD"), 2: (Decimal("30"), "USD")}
    assert AuditEvent.objects.filter(object_type="banking.balancesnapshot").count() == 3


def test_another_user_cannot_touch_the_account(alice, bob):
    account = new_account(alice)
    with pytest.raises(PermissionDenied):
        services.record_balance(Actor.for_user(bob), account, date(2026, 10, 1), Decimal("1"))
    with pytest.raises(PermissionDenied):
        services.update_account(Actor.for_user(bob), account, name="mine")
    with pytest.raises(PermissionDenied):
        services.set_archived(Actor.for_user(bob), account, True)
    assert not BalanceSnapshot.objects.exists()
    assert Account.objects.get(pk=account.pk).name == "Chequing"


def test_currency_is_locked_once_there_are_balances(alice):
    account = new_account(alice)
    services.update_account(Actor.for_user(alice), account, currency="USD")
    services.record_balance(Actor.for_user(alice), account, date(2026, 10, 1), Decimal("1"))
    with pytest.raises(ValidationError):
        services.update_account(Actor.for_user(alice), account, currency="CAD")
    assert Account.objects.get(pk=account.pk).currency == "USD"


def test_a_plaid_accounts_currency_is_locked(alice):
    account = Account.objects.create(user=alice, name="Linked", type="chequing", source="plaid")
    with pytest.raises(ValidationError, match="Plaid sets"):
        services.update_account(Actor.for_user(alice), account, currency="USD")
    services.update_account(Actor.for_user(alice), account, name="Renamed", type="savings")
    account.refresh_from_db()
    assert (account.name, account.type, account.currency) == ("Renamed", "savings", "CAD")


def test_archive_and_restore(alice):
    account = new_account(alice)
    services.set_archived(Actor.for_user(alice), account, True)
    assert Account.objects.get(pk=account.pk).archived
    services.set_archived(Actor.for_user(alice), account, False)
    assert not Account.objects.get(pk=account.pk).archived


def test_delete_balance(alice):
    account = new_account(alice, opening_balance=Decimal("5"))
    services.delete_balance(Actor.for_user(alice), account.balances.get())
    assert not account.balances.exists()
    assert AuditEvent.objects.filter(action="delete").count() == 1
