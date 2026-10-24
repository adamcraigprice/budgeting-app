from datetime import date
from decimal import Decimal

import pytest

from apps.banking.models import Account
from apps.transactions.models import Category, Transaction


@pytest.fixture
def chequing(alice):
    return Account.objects.create(user=alice, name="Chequing", type="chequing")


@pytest.fixture
def dining(alice):
    return Category.objects.get(user=alice, name="Dining")


@pytest.fixture
def spend(alice, chequing):
    """spend(category, "12.50", date) saves a CAD expense (a negative amount is a refund)."""

    def make(category, amount, day=date(2026, 10, 14), account=chequing, kind="expense"):
        return Transaction.objects.create(
            user=alice,
            account=account,
            date=day,
            amount=-Decimal(amount),
            currency=account.currency,
            merchant_name="Shop",
            category=category,
            kind=kind,
        )

    return make
