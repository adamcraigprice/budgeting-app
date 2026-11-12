from datetime import date
from decimal import Decimal

import pytest

from apps.banking import services as banking
from apps.core.audit import Actor
from apps.planning import services as planning_services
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


# The one-off forecasts' and averages' hand-worked history (test_oneoff_forecasts.py).


def spend(user, account, merchant, amount, day, cat=None, **fields):
    return services.create_transaction(
        Actor.for_user(user),
        account=account,
        date=day,
        merchant_name=merchant,
        amount=-Decimal(amount),
        category=cat,
        **fields,
    )


@pytest.fixture
def everyday(alice):
    return banking.create_account(
        Actor.for_user(alice),
        user=alice,
        name="Everyday",
        type="chequing",
        opening_balance=Decimal("5000.00"),
        balance_date=date(2026, 10, 10),
    )


@pytest.fixture
def history(alice, everyday):
    groceries, travel = category(alice, "Groceries"), category(alice, "Travel")
    for month in (7, 8, 9):
        for day in (1, 8, 15, 29):
            spend(alice, everyday, "Grocer", "50.00", date(2026, month, day), groceries)
    laptop = spend(alice, everyday, "Laptop Store", "1500.00", date(2026, 8, 20))
    planning_services.create_trip(
        Actor.for_user(alice),
        name="Montreal",
        start_date=date(2026, 9, 10),
        end_date=date(2026, 9, 14),
    )
    hotel = spend(alice, everyday, "Hotel", "600.00", date(2026, 9, 11), travel)
    dinner = spend(alice, everyday, "Bistro", "40.00", date(2026, 9, 12))
    return {"laptop": laptop, "hotel": hotel, "dinner": dinner}
