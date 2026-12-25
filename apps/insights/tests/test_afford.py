"""Can I afford it (afford.py): Home's own figures in words, and whether one purchase fits."""

from datetime import date
from decimal import Decimal

import pytest

from apps.banking import services as banking
from apps.budgets.models import Budget, SinkingFund
from apps.core.audit import Actor
from apps.insights import afford
from apps.planning.models import IncomePeriod, RecurringExpense
from apps.transactions.models import Category

# A Wednesday, with 4 days left in October counting it.
TODAY = date(2026, 10, 28)
D = Decimal


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setattr("django.utils.timezone.localdate", lambda *args, **kwargs: TODAY)


def budget(user, amount, name="Shopping"):
    category = Category.objects.get(user=user, name=name)
    return Budget.objects.create(
        user=user, category=category, amount=amount, start_date=date(2026, 1, 1)
    )


def bank(user, amount, kind="chequing"):
    return banking.create_account(
        Actor.for_user(user),
        user=user,
        name="Jordan's account",
        type=kind,
        opening_balance=D(amount),
        balance_date=TODAY,
    )


def planned(user):
    """$45.00 of bills tomorrow, then $1,450.00 of pay on Friday."""
    RecurringExpense.objects.create(
        user=user, label="Phone", amount="45.00", frequency="monthly", start_date=date(2026, 10, 29)
    )
    IncomePeriod.objects.create(
        user=user,
        label="Pay",
        amount="1450.00",
        basis="net",
        frequency="biweekly",
        start_date=date(2026, 10, 30),
    )


def verdict(user, price):
    return afford.now(user, TODAY).verdict(D(price))


def test_what_is_safe_to_spend(alice):
    budget(alice, "200.00")
    planned(alice)
    assert afford.now(alice, TODAY).summary() == (
        "$50.00 is safe to spend today, $200.00 in all through Oct 31. $200.00 is left in your "
        "budgets, with 3 days to go. $1,450.00 comes in on Oct 30, after $45.00 of bills."
    )


def test_a_purchase_within_today(alice):
    budget(alice, "200.00")
    assert verdict(alice, "50") == "Yes: $50.00 is within the $50.00 that's safe to spend today."


def test_a_purchase_that_uses_up_some_of_the_month(alice):
    budget(alice, "200.00")
    bank(alice, "1000.00")
    bank(alice, "300.00", "credit_card")
    planned(alice)
    assert verdict(alice, "150") == (
        "Yes, but it's more than the $50.00 that's safe to spend today. It would leave $50.00 of "
        "this month's budgets. You have $700.00 in cash after what you owe on credit cards, and "
        "$45.00 of bills due before your next pay: $505.00 would be left. $1,450.00 comes in on "
        "Oct 30."
    )


def test_a_purchase_over_the_budgets(alice, txn, category):
    budget(alice, "200.00")
    assert verdict(alice, "300") == (
        "Not within this month's budgets: $50.00 is safe to spend today and $200.00 is left for "
        "the month, so $300.00 would put you $100.00 over."
    )
    txn("-250.00", category("Shopping"), date(2026, 10, 5))
    assert verdict(alice, "300") == (
        "Not within this month's budgets: $0.00 is safe to spend today, you're already $50.00 "
        "over, and $300.00 more would make it $350.00."
    )


def test_a_purchase_goals_need_the_money_for(alice):
    budget(alice, "200.00")
    SinkingFund.objects.create(
        user=alice,
        name="Laptop",
        kind="goal",
        target_amount="180.00",
        start_date=date(2026, 10, 1),
        target_date=date(2026, 10, 31),
    )
    found = afford.now(alice, TODAY)
    assert found.safe.funds_this_month == D("180.00")
    assert found.verdict(D("20")).startswith("Yes, but it's more than the $5.00")
    assert found.verdict(D("20")).endswith("budgets after your goals and sinking funds.")
    assert found.verdict(D("60")) == (
        "Only by saving less: $5.00 is safe to spend today. $200.00 is left in this month's "
        "budgets, and your goals and sinking funds still need $180.00."
    )


def test_a_purchase_there_is_no_cash_for(alice):
    budget(alice, "5000.00")
    bank(alice, "100.00")
    planned(alice)
    assert verdict(alice, "80") == (
        "No, not right now. You have $100.00 in cash, and $45.00 of bills due before your next "
        "pay: you'd be $25.00 short. $1,450.00 comes in on Oct 30."
    )


def test_owing_more_than_the_cash_there_is(alice):
    bank(alice, "300.00")
    bank(alice, "1500.00", kind="credit_card")
    assert verdict(alice, "80") == (
        "No, not right now. You have −$1,200.00 in cash after what you owe on credit cards: "
        "you'd be $1,280.00 short."
    )


def test_with_no_budgets_or_nothing_at_all(alice):
    assert verdict(alice, "80") == "There are no budgets or bank balances to check against."
    assert afford.now(alice, TODAY).summary().startswith("No budgets yet, so there's no")
    bank(alice, "100.00")
    assert verdict(alice, "80") == "You have $100.00 in cash: $20.00 would be left."
