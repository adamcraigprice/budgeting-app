from datetime import date
from decimal import Decimal

from apps.budgets.models import Budget
from apps.planning.models import IncomePeriod, RecurringExpense
from apps.planning.plan import Planner
from apps.transactions.models import Category


def test_month_counts_each_payment_and_what_is_left(alice):
    IncomePeriod.objects.create(
        user=alice, label="Job", amount="1500.00", frequency="biweekly", start_date="2026-09-04"
    )
    IncomePeriod.objects.create(
        user=alice, label="Gift", amount="100.00", frequency="once", start_date="2026-10-09"
    )
    RecurringExpense.objects.create(
        user=alice, label="Rent", amount="795.00", start_date="2026-01-01"
    )
    plan = Planner(alice).month(date(2026, 10, 1))
    assert [(line.item.label, line.payments) for line in plan.income] == [("Job", 3), ("Gift", 1)]
    assert plan.total_income == Decimal("4600.00")
    assert plan.total_spending == Decimal("795.00")
    assert plan.left_over == Decimal("3805.00")


def test_gross_income_is_counted_and_reported(alice):
    IncomePeriod.objects.create(user=alice, label="Co-op", amount="10000", basis="gross")
    IncomePeriod.objects.create(user=alice, label="Side", amount="200", basis="net")
    plan = Planner(alice).month(date.today())
    assert (plan.gross_income, plan.net_income) == (Decimal("10000"), Decimal("200"))
    assert Decimal("0") < plan.gross_income_net < Decimal("10000")
    assert plan.total_income == plan.gross_income_net + Decimal("200")


def test_gross_income_is_taxed_on_what_the_year_pays(alice):
    """A Sep-Dec co-op at $5,000 is $20,000 for 2026, not $60,000 annualized."""
    IncomePeriod.objects.create(
        user=alice,
        label="Co-op",
        amount="5000",
        basis="gross",
        start_date="2026-09-01",
        end_date="2026-12-31",
    )
    plan = Planner(alice).month(date(2026, 10, 1))
    assert plan.income[0].net == Decimal("4647.19")  # 5,000 x 18,588.75 / 20,000
    assert plan.total_income == Decimal("4647.19")


def test_ended_and_future_items_are_left_out(alice):
    RecurringExpense.objects.create(
        user=alice, label="Old", amount="5", start_date="2026-01-01", end_date="2026-09-30"
    )
    RecurringExpense.objects.create(user=alice, label="Later", amount="5", start_date="2026-11-01")
    assert Planner(alice).month(date(2026, 10, 1)).expenses == []


def test_recurring_expenses_count_against_their_budget(alice):
    groceries = Category.objects.get(user=alice, name="Groceries")
    box = Category.objects.create(user=alice, name="Meal box", parent=groceries)
    Budget.objects.create(user=alice, category=groceries, amount="900.00", start_date="2026-01-01")
    Budget.objects.create(user=alice, category=box, amount="50.00", start_date="2026-01-01")
    dining = Category.objects.get(user=alice, name="Dining")
    Budget.objects.create(user=alice, category=dining, amount="50.00", start_date="2026-01-01")
    RecurringExpense.objects.create(
        user=alice,
        label="Box",
        amount="25.00",
        frequency="weekly",
        start_date="2026-10-05",
        category=box,
    )
    RecurringExpense.objects.create(
        user=alice,
        label="Fancy dinner club",
        amount="80.00",
        start_date="2026-10-01",
        category=dining,
    )
    plan = Planner(alice).month(date(2026, 10, 1))
    lines = {line.budget.category.name: line for line in plan.budgets}
    assert set(lines) == {"Groceries", "Dining"}  # the subcategory's budget sits inside
    assert (lines["Groceries"].covered, lines["Groceries"].extra) == (
        Decimal("100.00"),
        Decimal("800.00"),
    )
    assert lines["Dining"].extra == Decimal("0.00")  # recurring is already over the budget
    assert plan.total_spending == Decimal("100.00") + Decimal("80.00") + Decimal("800.00")


def test_weekly_budget_converts_to_the_month(alice):
    dining = Category.objects.get(user=alice, name="Dining")
    Budget.objects.create(
        user=alice, category=dining, amount="70", period="weekly", start_date="2026-01-01"
    )
    assert Planner(alice).month(date(2026, 10, 1)).budgets[0].amount == Decimal("310.00")


def test_cash_flow_runs_twelve_months_with_a_running_total(alice):
    IncomePeriod.objects.create(
        user=alice, label="Co-op", amount="4000", start_date="2027-01-01", end_date="2027-04-30"
    )
    RecurringExpense.objects.create(
        user=alice, label="Rent", amount="1000", start_date="2026-11-01"
    )
    months = Planner(alice).cash_flow(date(2026, 11, 15))
    assert len(months) == 12 and months[0].plan.span.start == date(2026, 11, 1)
    assert [m.plan.left_over for m in months[:3]] == [-1000, -1000, 3000]
    assert months[5].running_total == Decimal("10000")  # Nov-Apr: -2000 + 4 x 3000
    assert months[-1].running_total == Decimal("4000")


def test_planner_sees_only_my_rows(alice, bob):
    IncomePeriod.objects.create(user=bob, label="Bob's job", amount="9")
    assert Planner(alice).month(date.today()).income == []
