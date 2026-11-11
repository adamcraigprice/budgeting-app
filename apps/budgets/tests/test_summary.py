from datetime import date
from decimal import Decimal

from apps.banking.models import Account
from apps.budgets.models import Budget
from apps.budgets.periods import Period, Span
from apps.budgets.summary import overview
from apps.transactions.models import Category, Transaction

OCT = Span.containing(Period.MONTHLY, date(2026, 10, 1))


def test_net_spending_counts_subcategories_and_refunds(alice, dining, spend):
    coffee = Category.objects.create(user=alice, name="Coffee", parent=dining)
    Budget.objects.create(user=alice, category=dining, amount="250.00", start_date=OCT.start)
    spend(dining, "100.10")
    spend(coffee, "4.95")
    spend(dining, "-20.00")  # a refund
    spend(dining, "50", day=date(2026, 9, 30))  # last month
    [row] = overview(alice, OCT).rows
    assert row.spent == Decimal("85.05")
    assert row.remaining == Decimal("164.95") and not row.over
    assert (row.amount, row.approximate) == (Decimal("250.00"), False)


def test_transfers_other_users_and_usd_without_a_rate_are_left_out(
    alice, bob, dining, spend, valet_down
):
    Budget.objects.create(user=alice, category=dining, amount="100", start_date=OCT.start)
    usd = Account.objects.create(user=alice, name="US card", type="credit_card", currency="USD")
    spend(dining, "30")
    spend(dining, "40", account=usd)
    spend(dining, "500", kind="transfer")
    bob_account = Account.objects.create(user=bob, name="Bob", type="chequing")
    Transaction.objects.create(
        user=bob,
        account=bob_account,
        date=date(2026, 10, 3),
        amount="-60",
        merchant_name="X",
        category=Category.objects.get(user=bob, name="Dining"),
        kind="expense",
    )
    result = overview(alice, OCT)
    assert result.rows[0].spent == Decimal("30")
    assert result.unconverted == 1


def test_usd_rows_count_at_the_rate_on_their_date(alice, dining, spend, usd_rates, valet_down):
    Budget.objects.create(user=alice, category=dining, amount="100", start_date=OCT.start)
    usd = Account.objects.create(user=alice, name="US card", type="credit_card", currency="USD")
    usd_rates({date(2026, 10, 9): "1.4000", date(2026, 10, 13): "1.3500"})
    spend(dining, "30")
    spend(dining, "10.01", day=date(2026, 10, 12), account=usd)  # a holiday: Friday's rate
    spend(dining, "-2.00", day=date(2026, 10, 14), account=usd)  # a refund
    result = overview(alice, OCT)
    # 10.01 x 1.4 = 14.014 -> 14.01; -2 x 1.35 = -2.70
    assert result.rows[0].spent == Decimal("41.31")
    assert result.total_spent == Decimal("41.31")
    assert result.unconverted == 0


OCT_1 = date(2026, 10, 1)


def test_converted_amounts_and_totals(alice, dining, spend):
    groceries = Category.objects.get(user=alice, name="Groceries")
    coffee = Category.objects.create(user=alice, name="Coffee", parent=dining)
    Budget.objects.create(
        user=alice, category=dining, amount="300.00", period="monthly", start_date=OCT_1
    )
    Budget.objects.create(
        user=alice, category=coffee, amount="5.00", period="daily", start_date=OCT_1
    )
    Budget.objects.create(
        user=alice, category=groceries, amount="100.00", period="weekly", start_date=OCT_1
    )
    shopping = Category.objects.get(user=alice, name="Shopping")
    spend(dining, "50", day=date(2026, 10, 20))
    spend(coffee, "10", day=date(2026, 10, 21))
    spend(groceries, "120", day=date(2026, 10, 22))
    spend(shopping, "33", day=date(2026, 10, 22))
    spend(None, "7", day=date(2026, 10, 22))  # uncategorized

    week = Span.containing(Period.WEEKLY, date(2026, 10, 23))
    result = overview(alice, week)
    rows = {str(row.budget.category): row for row in result.rows}
    assert list(rows) == ["Dining", "Dining › Coffee", "Groceries"]
    assert (rows["Dining"].amount, rows["Dining"].approximate) == (Decimal("69.04"), True)
    assert rows["Dining"].spent == Decimal("60")
    assert rows["Dining › Coffee"].amount == Decimal("35.00")
    assert rows["Groceries"].over and rows["Groceries"].over_by == Decimal("20")
    # Coffee's budget sits inside Dining's, and its spending is counted once.
    assert result.total_budgeted == Decimal("169.04")
    assert result.total_spent == Decimal("180")
    assert result.unbudgeted_spent == Decimal("40")


def test_daily_and_weekly_budgets_use_the_days_in_the_month(alice, dining):
    groceries = Category.objects.get(user=alice, name="Groceries")
    Budget.objects.create(
        user=alice, category=dining, amount="5.00", period="daily", start_date=OCT.start
    )
    Budget.objects.create(
        user=alice, category=groceries, amount="70.00", period="weekly", start_date=OCT.start
    )
    february = Span.containing(Period.MONTHLY, date(2027, 2, 1))
    assert [row.amount for row in overview(alice, OCT).rows] == [
        Decimal("155.00"),
        Decimal("310.00"),
    ]
    assert [row.amount for row in overview(alice, february).rows] == [
        Decimal("140.00"),
        Decimal("280.00"),
    ]


def test_only_budgets_active_in_the_period(alice, dining):
    Budget.objects.create(user=alice, category=dining, amount="1", start_date=date(2026, 11, 1))
    assert overview(alice, OCT).rows == []
    assert len(overview(alice, OCT.next()).rows) == 1


def test_meter_bounds(alice, dining, spend):
    Budget.objects.create(user=alice, category=dining, amount="100.00", start_date=OCT.start)
    spend(dining, "130")
    [row] = overview(alice, OCT).rows
    assert (row.meter_low, row.meter_high, row.meter_value) == (
        Decimal("80.00"),
        Decimal("99.99"),
        Decimal("100.00"),
    )
