import json
from datetime import date
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from apps.banking import services
from apps.banking.models import (
    Account,
    BalanceSnapshot,
    HoldingSnapshot,
    InvestmentTransaction,
    Security,
)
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


def security(user, plaid_security_id="sec-1", **fields):
    fields = {"name": "Vanguard S&P 500", "ticker": "VFV.TO", "type": "etf", **fields}
    return services.save_security(Actor.system(), user, plaid_security_id, **fields)


def test_save_security_creates_then_updates(alice, bob):
    first = security(alice)
    assert security(alice, name="Vanguard S&P 500 Index ETF") == first
    assert Security.objects.get().name == "Vanguard S&P 500 Index ETF"
    # Each user has their own securities.
    assert security(bob).user == bob
    assert Security.objects.count() == 2


def test_replace_holdings_updates_adds_and_removes(alice):
    account = new_account(alice, name="TFSA", type="tfsa")
    vfv, xeqt, cash = security(alice), security(alice, "sec-2"), security(alice, "sec-3")
    day = date(2026, 10, 24)

    def holding(sec, value):
        return {"security": sec, "quantity": Decimal(1), "value": Decimal(value), "currency": "CAD"}

    actor = Actor.system()
    services.replace_holdings(actor, account, day, [holding(vfv, 10), holding(xeqt, 20)])
    services.replace_holdings(actor, account, day, [holding(vfv, 11), holding(cash, 5)])
    held = dict(HoldingSnapshot.objects.values_list("security_id", "value"))
    assert held == {vfv.pk: Decimal(11), cash.pk: Decimal(5)}
    actions = AuditEvent.objects.filter(object_type="banking.holdingsnapshot")
    assert sorted(actions.values_list("action", flat=True)) == [
        "create",
        "create",
        "create",
        "delete",
        "update",
    ]


def test_save_investment_transaction_once_per_plaid_id(alice):
    account = new_account(alice, name="TFSA", type="tfsa")
    fields = {"date": date(2026, 10, 1), "type": "cash", "amount": Decimal(500)}
    row, created = services.save_investment_transaction(Actor.system(), account, "inv-1", **fields)
    assert created is True
    again, created = services.save_investment_transaction(
        Actor.system(), account, "inv-1", **(fields | {"amount": Decimal(400)})
    )
    assert (again, created) == (row, False)
    assert InvestmentTransaction.objects.get().amount == Decimal(400)


def test_investment_writes_are_the_owners_only(alice, bob):
    account = new_account(alice, name="TFSA", type="tfsa")
    with pytest.raises(PermissionDenied):
        services.save_security(Actor.for_user(bob), alice, "sec-1", type="etf")
    with pytest.raises(PermissionDenied):
        services.replace_holdings(Actor.for_user(bob), account, date(2026, 10, 1), [])
    with pytest.raises(PermissionDenied):
        services.save_investment_transaction(
            Actor.for_user(bob), account, "inv-1", date=date(2026, 10, 1), type="cash", amount=1
        )


def test_a_holding_cant_use_another_users_account_or_security(alice, bob):
    account = new_account(alice, name="TFSA", type="tfsa")
    holding = {"quantity": Decimal(1), "value": Decimal(1), "currency": "CAD"}
    with pytest.raises(ValidationError):
        services.replace_holdings(
            Actor.system(), account, date(2026, 10, 1), [holding | {"security": security(bob)}]
        )
    with pytest.raises(ValidationError):
        services.save_investment_transaction(
            Actor.system(),
            account,
            "inv-1",
            date=date(2026, 10, 1),
            type="buy",
            amount=Decimal(-1),
            security=security(bob, "sec-bob"),
        )
