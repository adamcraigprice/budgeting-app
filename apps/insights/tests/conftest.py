from datetime import date
from decimal import Decimal

import pytest

from apps.banking.models import Account
from apps.transactions.models import Category, Transaction


@pytest.fixture
def chequing(alice):
    return Account.objects.create(user=alice, name="Chequing", type="chequing")


@pytest.fixture
def usd(alice):
    return Account.objects.create(user=alice, name="US", type="chequing", currency="USD")


@pytest.fixture
def category(alice):
    """category("Dining") is one of alice's default categories."""
    return lambda name: Category.objects.get(user=alice, name=name)


@pytest.fixture
def txn(alice, chequing):
    """txn("-12.50", category, date) saves a row in alice's chequing account. Kind follows the
    category, or the sign when uncategorized."""

    def make(
        amount,
        category=None,
        day=date(2026, 10, 14),
        account=chequing,
        user=alice,
        merchant="Shop",
    ):
        amount = Decimal(amount)
        kind = category.kind if category else ("expense" if amount < 0 else "income")
        return Transaction.objects.create(
            user=user,
            account=account,
            date=day,
            amount=amount,
            currency=account.currency,
            merchant_name=merchant,
            category=category,
            kind=kind,
        )

    return make


@pytest.fixture
def older(alice, chequing):
    """A transfer in January, which counts in no total: the transactions cover every month and
    week after it, so averages and comparisons have something to stand on."""
    return Transaction.objects.create(
        user=alice,
        account=chequing,
        date=date(2026, 1, 2),
        amount=Decimal("500.00"),
        currency="CAD",
        merchant_name="Savings",
        kind="transfer",
    )


# The AI app's fake provider and AI-on user, for the check-ins' AI prose.
from apps.ai.tests.conftest import ai_user, fake_llm  # noqa: E402, F401
