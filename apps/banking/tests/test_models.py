from datetime import date
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError

from apps.banking.models import (
    TYPE_GROUPS,
    Account,
    AccountType,
    BalanceSnapshot,
    InvestmentTransaction,
)


def test_every_type_has_a_group():
    assert set(TYPE_GROUPS) == set(AccountType)


@pytest.mark.parametrize(
    ("type", "group", "is_debt"),
    [
        ("chequing", "cash", False),
        ("credit_card", "debt", True),
        ("loan", "debt", True),
        ("tfsa", "registered", False),
        ("non_registered", "non_registered", False),
    ],
)
def test_group_follows_type(type, group, is_debt):
    account = Account(type=type)
    assert (account.group, account.is_debt) == (group, is_debt)


@pytest.mark.parametrize("last4", ["123", "12345", "12a4"])
def test_last4_must_be_four_digits(alice, last4):
    account = Account(user=alice, name="Visa", type="credit_card", last4=last4)
    with pytest.raises(ValidationError) as error:
        account.full_clean()
    assert "last4" in error.value.message_dict


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("name", "Chequing 1234567"),
        ("name", "Visa 4520 1234 5678 9012"),
        ("institution_name", "BMO 00123"),
        ("notes", "transit 12345"),
    ],
)
def test_account_numbers_are_rejected_in_free_text(alice, field, value):
    fields = {"name": "Chequing", "type": "chequing", field: value}
    with pytest.raises(ValidationError) as error:
        Account(user=alice, **fields).full_clean()
    assert field in error.value.message_dict


def test_name_and_last4_are_encrypted_at_rest(alice):
    from django.db import connection

    account = Account.objects.create(
        user=alice, name="Joint chequing", type="chequing", last4="4321"
    )
    with connection.cursor() as cursor:
        cursor.execute("SELECT name, last4 FROM banking_account WHERE id = %s", [account.pk.hex])
        raw = cursor.fetchone()
    assert "Joint" not in raw[0] and "4321" not in raw[1]
    assert Account.objects.get(pk=account.pk).name == "Joint chequing"


def test_one_balance_per_account_per_date(alice):
    account = Account.objects.create(user=alice, name="Chequing", type="chequing")
    BalanceSnapshot.objects.create(user=alice, account=account, date=date(2026, 10, 1), balance=1)
    with pytest.raises(IntegrityError):
        BalanceSnapshot.objects.create(
            user=alice, account=account, date=date(2026, 10, 1), balance=2
        )


def test_latest_balance_annotation(alice):
    account = Account.objects.create(user=alice, name="Chequing", type="chequing")
    for day, amount in [(1, "10.00"), (5, "50.00"), (3, "30.00")]:
        BalanceSnapshot.objects.create(
            user=alice, account=account, date=date(2026, 10, day), balance=amount
        )
    annotated = Account.objects.with_latest_balance().get()
    assert annotated.latest_balance == Decimal("50.00")
    assert annotated.latest_balance_date == date(2026, 10, 5)


@pytest.mark.parametrize(
    ("type", "moves_units"),
    [("buy", True), ("sell", True), ("transfer", True), ("cash", False), ("fee", False)],
)
def test_only_trades_and_transfers_move_units(type, moves_units):
    assert InvestmentTransaction(type=type).moves_units is moves_units
