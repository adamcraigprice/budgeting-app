from datetime import date
from decimal import Decimal

import pytest

from apps.banking import services as banking
from apps.core.audit import Actor
from apps.transactions import services
from apps.transactions.models import Category


@pytest.fixture
def chequing(alice):
    return banking.create_account(Actor.for_user(alice), name="Chequing", type="chequing")


@pytest.fixture
def visa(alice):
    return banking.create_account(Actor.for_user(alice), name="Visa", type="credit_card")


def category(user, name):
    return Category.objects.get(user=user, name=name)


def add(user, account, merchant="Pizza Nova", amount="-12.50", day=1, **fields):
    """A manual transaction through the service, on 2026-10-<day>."""
    return services.create_transaction(
        Actor.for_user(user),
        account=account,
        date=date(2026, 10, day),
        merchant_name=merchant,
        amount=Decimal(amount),
        **fields,
    )
