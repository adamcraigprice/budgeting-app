"""The AI's view of stored rows: only the allowed fields, never names, numbers or raw text.
tests/leak/ runs these builders over salted fake statements and Plaid payloads."""

from datetime import date
from decimal import Decimal

from apps.ai import prompt_data
from apps.banking import services as banking
from apps.core.audit import Actor
from apps.imports import services as imports
from apps.imports.models import ImportRow
from apps.imports.tests.conftest import fixture_bytes
from apps.transactions import services as transactions
from apps.transactions.models import Category


def test_transaction_has_only_the_allowed_fields(alice):
    actor = Actor.for_user(alice)
    account = banking.create_account(
        actor, user=alice, name="Jordan's Chequing", type="chequing", last4="4567", notes="x"
    )
    dining = Category.objects.get(user=alice, name="Dining")
    row = transactions.create_transaction(
        actor,
        account=account,
        merchant_name="Pizza Nova",
        amount=Decimal("-45.67"),
        date=date(2026, 10, 1),
        category=dining,
        raw_description="PIZZA NOVA #123 TORONTO",
        notes="Birthday dinner",
    )
    assert prompt_data.transaction(row) == {
        "date": "2026-10-01",
        "merchant": "Pizza Nova",
        "amount": "-45.67",
        "currency": "CAD",
        "category": "Dining",
    }


def test_an_import_row_takes_its_accounts_currency(alice):
    actor = Actor.for_user(alice)
    account = banking.create_account(actor, user=alice, name="Chequing", type="chequing")
    imports.create_batch(actor, account, fixture_bytes("bmo_bank.csv"))
    row = ImportRow.objects.filter(user=alice).select_related("category").first()
    data = prompt_data.transaction(row)
    assert set(data) == {"date", "merchant", "amount", "currency", "category"}
    assert data["currency"] == "CAD"


def test_uncategorized_is_none(alice):
    actor = Actor.for_user(alice)
    account = banking.create_account(actor, user=alice, name="Chequing", type="chequing")
    row = transactions.create_transaction(
        actor,
        account=account,
        merchant_name="Zzz Unknown Shop",
        amount=Decimal("-1"),
        date=date(2026, 10, 1),
    )
    assert prompt_data.transaction(row)["category"] is None


def test_account_has_type_currency_and_latest_balance_only(alice):
    actor = Actor.for_user(alice)
    account = banking.create_account(
        actor,
        user=alice,
        name="Jordan Quinlan TFSA",
        type="tfsa",
        currency="USD",
        last4="9012",
        institution_name="Wealthsimple",
    )
    assert prompt_data.account(account) == {"type": "tfsa", "currency": "USD", "balance": None}
    banking.record_balance(actor, account, date(2026, 9, 30), Decimal("100.00"))
    banking.record_balance(actor, account, date(2026, 10, 31), Decimal("250.50"))
    assert prompt_data.account(account) == {
        "type": "tfsa",
        "currency": "USD",
        "balance": "250.50",
    }
