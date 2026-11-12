"""What a budget saves: the category's recent average (runway's full months, subcategories
counted, one-offs left out) against the budget as an average month. Hand-worked numbers: today
is 15 Oct 2026; Dining spends $510 in July, $520 in August (plus a $640 one-off left out) and
$560 in September ($30 of it Coffee, a subcategory): $530.00 a month."""

from datetime import date
from decimal import Decimal

import pytest

from apps.banking import services as banking
from apps.budgets.periods import Period
from apps.core.audit import Actor
from apps.planning.budget_savings import budget_savings, monthly
from apps.transactions import services as transactions
from apps.transactions.models import Category

pytestmark = pytest.mark.django_db

TODAY = date(2026, 10, 15)


def category(user, name):
    return Category.objects.get(user=user, name=name)


def spend(user, where, name, amount, day, **fields):
    found = transactions.create_transaction(
        Actor.for_user(user),
        account=where,
        merchant_name=f"Shop {day:%m%d}",
        amount=Decimal(amount),
        date=day,
        category=category(user, name),
    )
    if fields:
        transactions.set_one_off(Actor.for_user(user), found, fields["one_off"])
    return found


@pytest.fixture
def diner(alice):
    where = banking.create_account(
        Actor.for_user(alice),
        user=alice,
        name="Everyday",
        type="chequing",
        opening_balance=Decimal("100.00"),
        balance_date=date(2026, 10, 10),
    )
    transactions.create_category(
        Actor.for_user(alice),
        user=alice,
        name="Coffee",
        kind="expense",
        parent=category(alice, "Dining"),
    )
    for name, amount, day in [
        ("Dining", "-260.00", date(2026, 7, 3)),
        ("Dining", "-250.00", date(2026, 7, 20)),
        ("Dining", "-270.00", date(2026, 8, 5)),
        ("Dining", "-250.00", date(2026, 8, 22)),
        ("Dining", "-280.00", date(2026, 9, 4)),
        ("Coffee", "-30.00", date(2026, 9, 10)),
        ("Dining", "-250.00", date(2026, 9, 27)),
        ("Dining", "-90.00", date(2026, 10, 3)),  # this month: not averaged
        ("Groceries", "-400.00", date(2026, 8, 9)),
    ]:
        spend(alice, where, name, amount, day)
    spend(alice, where, "Dining", "-640.00", date(2026, 8, 15), one_off="yes")
    spend(alice, where, "Groceries", "-900.00", date(2026, 9, 12), one_off="yes")
    return alice


def test_a_budget_under_recent_spending_saves_the_difference(diner):
    found = budget_savings(diner, category(diner, "Dining"), Decimal("300"), "monthly", TODAY)
    assert [s.start for s in found.spans] == [date(2026, 7, 1), date(2026, 8, 1), date(2026, 9, 1)]
    assert (found.average, found.budget) == (Decimal("530.00"), Decimal("300.00"))
    assert (found.per_month, found.per_year) == (Decimal("230.00"), Decimal("2760.00"))


def test_only_the_categorys_one_offs_are_left_out_and_counted(diner):
    found = budget_savings(diner, category(diner, "Dining"), Decimal("300"), "monthly", TODAY)
    assert (found.one_offs.amount, found.one_offs.totals.count) == (Decimal("640.00"), 1)
    assert found.one_offs.unnamed == "1 marked by you"


def test_a_subcategory_counts_only_its_own_rows(diner):
    found = budget_savings(diner, category(diner, "Coffee"), Decimal("5"), "monthly", TODAY)
    assert (found.average, found.per_month) == (Decimal("10.00"), Decimal("5.00"))
    assert not found.one_offs


def test_a_budget_above_recent_spending_saves_nothing(diner):
    found = budget_savings(diner, category(diner, "Dining"), Decimal("600"), "monthly", TODAY)
    assert found.per_month == Decimal("-70.00")


def test_weekly_and_daily_budgets_compare_as_an_average_month():
    assert monthly(Decimal("60"), Period.WEEKLY) == Decimal("260.71")
    assert monthly(Decimal("10"), Period.DAILY) == Decimal("304.17")
    assert monthly(Decimal("300"), Period.MONTHLY) == Decimal("300.00")


def test_no_full_month_of_spending_has_no_average(alice):
    found = budget_savings(alice, category(alice, "Dining"), Decimal("300"), "monthly", TODAY)
    assert (found.spans, found.average, found.per_month, found.per_year) == ((), None, None, None)


def test_another_users_spending_never_counts(diner, bob):
    found = budget_savings(bob, category(bob, "Dining"), Decimal("300"), "monthly", TODAY)
    assert found.average is None
