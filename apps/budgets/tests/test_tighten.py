"""Tightening this week: caps from the usual week (or a lower budget), cut and rounded down,
never below what's spent, fixed costs left out."""

from datetime import date, timedelta
from decimal import Decimal

from apps.budgets import tighten
from apps.budgets.models import Budget
from apps.planning.models import RecurringExpense
from apps.transactions.models import Category

TODAY = date(2026, 10, 22)  # a Thursday: 4 days left, today included
MONDAY = date(2026, 10, 19)


def usual(spend, category, weekly_amount):
    """The same spending in each of the 8 weeks before this one."""
    for week in range(1, tighten.USUAL_WEEKS + 1):
        spend(category, weekly_amount, day=MONDAY - timedelta(weeks=week) + timedelta(days=2))


def test_cap_cuts_the_usual_week_and_spreads_what_is_left(alice, dining, spend):
    usual(spend, dining, "100.00")
    spend(dining, "30.00", day=MONDAY)
    spend(dining, "5.00", day=MONDAY - timedelta(days=1))  # last week, counted in usual
    result = tighten.week(alice, TODAY)
    [cap] = result.caps
    assert cap.category == dining
    assert cap.usual == Decimal("100.62")  # (800 + 5) / 8
    assert cap.spent == Decimal("30.00")
    assert cap.cap == Decimal("80.00")  # 100.62 less 20% = 80.50, down to $5
    assert cap.left == Decimal("50.00")
    assert result.days_left == 4
    assert result.per_day(cap) == Decimal("12.50")
    assert cap.saves == Decimal("20.62")
    assert result.total_saves == Decimal("20.62")
    # 20.62 a week over October's 31 days.
    assert result.monthly_saves == Decimal("91.32")


def test_a_lower_budget_sets_the_cap_and_pace_is_flagged(alice, dining, spend):
    usual(spend, dining, "100.00")
    Budget.objects.create(
        user=alice, category=dining, amount="50.00", period="weekly", start_date="2026-01-01"
    )
    spend(dining, "45.00", day=MONDAY)
    [cap] = tighten.week(alice, TODAY).caps
    assert cap.budget == Decimal("50.00")
    assert cap.cap == Decimal("45.00")  # 50 less 20% is 40, but 45 is already spent
    assert cap.left == Decimal("0.00")
    assert cap.over_pace  # 45 > 50 x 4/7


def test_fixed_costs_other_users_and_uncategorized_are_left_out(alice, bob, dining, spend):
    rent = Category.objects.get(user=alice, name="Rent")
    usual(spend, rent, "400.00")
    usual(spend, None, "60.00")
    RecurringExpense.objects.create(
        user=alice, label="Rent", amount="1600", start_date="2026-01-01", category=rent
    )
    result = tighten.week(alice, TODAY)
    assert result.caps == []
    assert result.fixed == ["Rent"]
    assert tighten.week(bob, TODAY).caps == []


def test_subcategories_roll_into_their_parent_and_biggest_saving_comes_first(alice, dining, spend):
    coffee = Category.objects.create(user=alice, name="Coffee", parent=dining)
    shopping = Category.objects.get(user=alice, name="Shopping")
    usual(spend, coffee, "40.00")
    usual(spend, shopping, "200.00")  # under the one-off rule's $250
    caps = tighten.week(alice, TODAY).caps
    assert [cap.category.name for cap in caps] == ["Shopping", "Dining"]
    assert [cap.cap for cap in caps] == [Decimal("160.00"), Decimal("30.00")]
