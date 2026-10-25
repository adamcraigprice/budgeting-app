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


# --- Unsaved changes and the comparison (the AI bundle's effect on projected savings) ---


def test_changes_are_planned_as_if_saved_without_saving(alice):
    from apps.planning.plan import compare

    coop = IncomePeriod(
        user=alice,
        label="Co-op",
        amount=Decimal("10000.00"),
        basis="gross",
        frequency="monthly",
        start_date=date(2027, 1, 1),
        end_date=date(2027, 4, 30),
    )
    rent = RecurringExpense(
        user=alice,
        label="Rent",
        amount=Decimal("795.00"),
        frequency="monthly",
        start_date=date(2027, 1, 1),
        end_date=date(2027, 4, 30),
    )
    result = compare(alice, [coop, rent], date(2026, 10, 25))
    assert [m.span.start for m in result.months][:3] == [
        date(2026, 10, 1),
        date(2026, 11, 1),
        date(2026, 12, 1),
    ]
    assert len(result.months) == 12
    changed = result.changed
    assert [m.span.start.month for m in changed] == [1, 2, 3, 4]
    # $40,000 gross in 2027, each month's net the same share; less $795 rent.
    net = Planner(alice, [coop]).net_pay.net_of(Decimal("10000.00"), 2027)
    assert all(m.before == 0 and m.after == net - Decimal("795.00") for m in changed)
    assert result.total_change == 4 * (net - Decimal("795.00"))
    assert result.average_before == 0
    assert result.average_change == (result.total_change / 12).quantize(Decimal("0.01"))
    assert not IncomePeriod.objects.exists() and not RecurringExpense.objects.exists()


def test_an_edited_budget_replaces_the_saved_one(alice):
    from apps.planning.plan import compare

    dining = Category.objects.get(user=alice, name="Dining")
    budget = Budget.objects.create(
        user=alice, category=dining, amount="400.00", start_date="2026-01-01"
    )
    edited = Budget.objects.get(pk=budget.pk)
    edited.amount = Decimal("300.00")
    result = compare(alice, [edited], date(2026, 10, 25))
    assert all(m.change == Decimal("100.00") for m in result.months)
    assert Budget.objects.get().amount == Decimal("400.00")


def test_the_window_moves_to_a_change_past_it(alice):
    from apps.planning.plan import compare

    later = RecurringExpense(
        user=alice, label="Later", amount=Decimal("50.00"), start_date=date(2028, 3, 5)
    )
    result = compare(alice, [later], date(2026, 10, 25))
    assert result.months[0].span.start == date(2028, 3, 1)
    assert result.months[0].change == Decimal("-50.00")
