from datetime import date
from decimal import Decimal

import pytest

from apps.budgets.models import Budget
from apps.insights import trends
from apps.insights.charts import OTHER_NAME, month_containing
from apps.planning.models import RecurringExpense
from apps.transactions.models import Category

pytestmark = pytest.mark.django_db

OCT = month_containing(date(2026, 10, 1))
TODAY = date(2026, 10, 14)  # a Wednesday


@pytest.fixture
def buy(txn):
    """buy("-12.50", category, day, "Cafe") saves an expense row from that merchant."""

    def make(amount, category=None, day=TODAY, merchant="Shop", **kwargs):
        row = txn(amount, category, day, **kwargs)
        if merchant != "Shop":
            row.merchant_name = merchant
            row.save()
        return row

    return make


class TestMonthOverMonth:
    def test_categories_this_month_against_last(self, alice, category, buy):
        buy("-100.00", category("Groceries"), date(2026, 10, 3))
        buy("-80.00", category("Groceries"), date(2026, 9, 30))
        buy("-20.00", category("Dining"), date(2026, 9, 1))
        buy("-5.00", category("Dining"), date(2026, 8, 31))  # before last month
        result = trends.month_over_month(alice, OCT)
        assert [(r.name, r.this_month, r.last_month) for r in result.rows] == [
            ("Groceries", Decimal("100.00"), Decimal("80.00")),
            ("Dining", Decimal("0.00"), Decimal("20.00")),
        ]
        groceries, dining = result.rows
        assert groceries.change == Decimal("20.00")
        assert groceries.change_share == Decimal("25.0")
        assert dining.difference == Decimal("20.00") and dining.change_share == Decimal("100.0")
        assert result.total.this_month == Decimal("100.00")
        assert result.total.last_month == Decimal("100.00")
        assert result.total.change == 0

    def test_refunds_and_subcategories(self, alice, category, buy):
        dining = category("Dining")
        coffee = Category.objects.create(user=alice, name="Coffee", kind="expense", parent=dining)
        buy("-10.00", coffee, date(2026, 10, 2))
        buy("-30.00", dining, date(2026, 10, 3))
        buy("5.00", dining, date(2026, 10, 4))  # refund
        (row,) = trends.month_over_month(alice, OCT).rows
        assert (row.name, row.this_month, row.change_share) == ("Dining", Decimal("35.00"), None)

    def test_a_refund_with_nothing_spent_counts_in_the_total(self, alice, category, buy):
        """The page said "$228.97 so far" and "Spent $300.00" for one month (ISSUE-706)."""
        for month in (9, 10):
            buy("-300.00", category("Groceries"), date(2026, month, 3))
        buy("71.03", category("Shopping"), date(2026, 10, 4))
        result = trends.month_over_month(alice, OCT)
        assert [r.name for r in result.rows] == ["Groceries"]  # nothing to draw for Shopping
        assert (result.total.this_month, result.total.last_month) == (
            Decimal("228.97"),
            Decimal("300.00"),
        )
        assert [(r.name, r.this_month) for r in result.table] == [
            ("Groceries", Decimal("300.00")),
            ("Shopping", Decimal("-71.03")),
        ]

    def test_the_rest_are_grouped(self, alice, buy):
        for i in range(10):
            category = Category.objects.create(user=alice, name=f"Cat {i}", kind="expense")
            buy(f"-{i + 1}.00", category, date(2026, 10, 5))
        rows = trends.month_over_month(alice, OCT).rows
        assert len(rows) == 9
        assert rows[-1].name == OTHER_NAME and rows[-1].this_month == Decimal("3.00")

    def test_usd_counts_at_its_rate(self, alice, usd, category, buy, usd_rates):
        usd_rates({date(2026, 10, 2): "1.4"})
        buy("-10.00", category("Dining"), date(2026, 10, 2), account=usd)
        result = trends.month_over_month(alice, OCT)
        assert result.rows[0].this_month == Decimal("14.00")
        assert result.unconverted == 0

    def test_usd_without_a_rate_is_counted(self, alice, usd, category, buy, valet_down):
        buy("-10.00", category("Dining"), date(2026, 10, 2), account=usd)
        result = trends.month_over_month(alice, OCT)
        assert result.rows == [] and result.unconverted == 1

    def test_empty(self, alice):
        result = trends.month_over_month(alice, OCT)
        assert result.rows == [] and result.total.this_month == 0


class TestWeekOverWeek:
    def test_monday_weeks_ending_this_week(self, alice, category, buy):
        buy("-10.00", category("Dining"), date(2026, 10, 12))  # Monday this week
        buy("-7.00", category("Dining"), date(2026, 10, 11))  # Sunday last week
        buy("-3.00", category("Dining"), date(2026, 10, 5))
        buy("-99.00", category("Dining"), date(2026, 10, 20))  # next week
        result = trends.week_over_week(alice, OCT, TODAY)
        assert len(result.spans) == trends.WEEKS
        assert result.spans[-1].start == date(2026, 10, 12)
        assert result.spans[0].start == date(2026, 7, 27)
        assert result.amounts[-2:] == [Decimal("10.00"), Decimal("10.00")]
        assert result.partial
        assert result.labels[-1] == "Oct 12"
        # One full week since the first transaction on Monday the 5th.
        assert result.average == Decimal("10.00")

    def test_the_average_counts_every_full_week_covered(self, alice, category, buy, older):
        buy("-10.00", category("Dining"), date(2026, 10, 12))  # this week, still going
        buy("-22.00", category("Dining"), date(2026, 10, 5))
        # 11 full weeks, $22 in them.
        assert trends.week_over_week(alice, OCT, TODAY).average == Decimal("2.00")

    def test_a_past_month_ends_with_its_last_week(self, alice, category, buy):
        buy("-10.00", category("Dining"), date(2026, 9, 30))
        result = trends.week_over_week(alice, month_containing(date(2026, 9, 1)), TODAY)
        assert result.spans[-1].start == date(2026, 9, 28)
        assert not result.partial
        assert result.amounts[-1] == Decimal("10.00")
        assert result.average == Decimal("10.00")  # it began by the Wednesday: a full week

    def test_no_average_before_a_full_week(self, alice, category, buy):
        buy("-10.00", category("Dining"), date(2026, 10, 9))  # a Friday
        assert trends.week_over_week(alice, OCT, TODAY).average is None

    def test_empty(self, alice):
        assert not trends.week_over_week(alice, OCT, TODAY).has_data


class TestSavingsRate:
    def test_rate_per_month_and_overall(self, alice, category, buy):
        buy("2000.00", category("Pay"), date(2026, 10, 1))
        buy("-500.00", category("Rent"), date(2026, 10, 2))
        buy("1000.00", category("Pay"), date(2026, 9, 1))
        buy("-1500.00", category("Rent"), date(2026, 9, 2))
        buy("-100.00", category("Rent"), date(2026, 8, 2))  # no income in August
        result = trends.savings_rate(alice, OCT)
        assert result.rates[-3:] == [None, Decimal("-50.0"), Decimal("75.0")]
        assert result.saved[-1] == Decimal("1500.00")
        # (1500 - 500) / 3000
        assert result.overall == Decimal("33.3")
        assert result.has_data

    def test_no_income_has_no_rate(self, alice, category, buy):
        buy("-100.00", category("Rent"), date(2026, 10, 2))
        result = trends.savings_rate(alice, OCT)
        assert not result.has_data and result.overall is None

    def test_a_month_covered_only_at_its_end_has_none(self, alice, category, buy):
        buy("2.67", category("Pay"), date(2026, 9, 28))
        buy("-25.04", category("Groceries"), date(2026, 9, 29))
        result = trends.savings_rate(alice, OCT)
        assert not result.has_data and result.overall is None
        assert result.not_covered.start == date(2026, 9, 1)
        assert result.income[-2] == Decimal("2.67")
        buy("100.00", category("Pay"), date(2026, 10, 1))
        assert trends.savings_rate(alice, OCT).overall == Decimal("100.0")


class TestTopMerchants:
    def test_most_spending_first_with_purchases(self, alice, category, buy):
        buy("-10.00", category("Dining"), date(2026, 10, 1), "Cafe")
        buy("-15.00", category("Dining"), date(2026, 10, 2), "CAFE ")
        buy("-60.00", category("Groceries"), date(2026, 10, 3), "Grocer")
        buy("-20.00", category("Groceries"), date(2026, 10, 4), "Grocer")
        buy("30.00", category("Groceries"), date(2026, 10, 5), "Grocer")  # refund
        buy("-5.00", category("Shopping"), date(2026, 10, 6), "Kiosk")
        buy("5.00", category("Shopping"), date(2026, 10, 7), "Kiosk")  # nets to zero
        buy("-99.00", category("Shopping"), date(2026, 9, 7), "Earlier")
        result = trends.top_merchants(alice, OCT)
        assert [(m.name, m.amount, m.purchases, m.share) for m in result.merchants] == [
            ("Grocer", Decimal("50.00"), 2, Decimal("66.7")),
            ("CAFE", Decimal("25.00"), 2, Decimal("33.3")),
        ]
        assert result.total == Decimal("75.00")
        assert "q=%22Grocer" in result.merchants[0].url
        assert "start=2026-10-01" in result.merchants[0].url

    def test_only_the_top_ten(self, alice, category, buy):
        for i in range(12):
            buy(f"-{i + 1}.00", category("Dining"), date(2026, 10, 1), f"Place {i}")
        merchants = trends.top_merchants(alice, OCT).merchants
        assert len(merchants) == 10 and merchants[0].name == "Place 11"


class TestHeatmap:
    def test_calendar_weeks_and_levels(self, alice, category, buy):
        buy("-100.00", category("Groceries"), date(2026, 10, 1))
        buy("-25.00", category("Dining"), date(2026, 10, 2))
        buy("-60.00", category("Groceries"), date(2026, 10, 3))
        buy("10.00", category("Groceries"), date(2026, 10, 4))  # a refund only
        result = trends.heatmap(alice, OCT, TODAY)
        # October 2026 starts on a Thursday and ends on a Saturday.
        assert result.weeks[0][:3] == [None, None, None]
        assert result.weeks[-1][-1] is None
        assert len(result.weeks) == 5
        days = {d.day.day: d for d in result.days}
        assert len(days) == 31
        # Ranked: $25 is the lowest of three spending days, $100 the highest.
        assert (days[1].level, days[2].level, days[3].level) == (4, 2, 3)
        assert days[2].dined and not days[1].dined
        assert days[4].no_spend and days[4].spent == 0
        assert days[5].no_spend
        assert days[15].future and not days[15].no_spend
        assert result.highest == Decimal("100.00")

    def test_levels_rank_days_and_ties_share_one(self):
        amounts = [Decimal(n) for n in ("5", "5", "10", "20", "30", "40", "50", "1400")]
        levels = trends._levels(amounts)
        assert [levels[a] for a in amounts] == [1, 1, 2, 2, 3, 3, 4, 4]
        assert trends._levels([Decimal("9")]) == {Decimal("9"): 4}

    def test_empty(self, alice):
        result = trends.heatmap(alice, OCT, TODAY)
        assert not result.has_data
        assert all(d.level == 0 for d in result.days)


class TestStreaks:
    def test_no_spend_and_dining(self, alice, category, buy):
        dining = category("Dining")
        coffee = Category.objects.create(user=alice, name="Coffee", kind="expense", parent=dining)
        buy("-12.00", dining, date(2026, 9, 28))
        buy("-5.00", coffee, date(2026, 10, 3))
        buy("-30.00", category("Groceries"), date(2026, 10, 3))
        buy("-8.00", dining, date(2026, 10, 9))
        buy("-40.00", category("Groceries"), date(2026, 10, 12))
        buy("-9.00", dining, date(2026, 10, 20))  # after today
        result = trends.streaks(alice, OCT, TODAY)
        assert result.days_counted == 14
        assert result.no_spend_days == 11
        assert result.has_dining and result.dining_days == 2
        assert result.longest_without_dining == 5  # 4th to 8th, and 10th to 14th
        assert result.days_since_dining == 5

    def test_since_dining_reaches_before_the_month(self, alice, category, buy):
        buy("-12.00", category("Dining"), date(2026, 9, 28))
        result = trends.streaks(alice, OCT, TODAY)
        assert result.days_since_dining == 16
        assert result.longest_without_dining == 14
        assert result.no_spend_days == 14

    def test_a_past_month_counts_to_its_end(self, alice):
        result = trends.streaks(alice, month_containing(date(2026, 9, 1)), TODAY)
        assert result.days_counted == 30 and result.days_since_dining is None

    def test_a_future_month_counts_nothing(self, alice):
        result = trends.streaks(alice, month_containing(date(2026, 11, 1)), TODAY)
        assert result.days_counted == 0

    def test_without_a_dining_category(self, alice, category):
        category("Dining").delete()
        assert not trends.streaks(alice, OCT, TODAY).has_dining


class TestProjection:
    def test_spent_bills_and_pace(self, alice, category, buy):
        # July to September: 92 days, $920 of everyday spending plus rent.
        for month in (7, 8, 9):
            buy("-1000.00", category("Rent"), date(2026, month, 1), "Landlord")
        buy("-920.00", category("Groceries"), date(2026, 7, 15))
        buy("-1000.00", category("Rent"), date(2026, 10, 1), "Landlord")
        buy("-50.00", category("Groceries"), date(2026, 10, 2))
        RecurringExpense.objects.create(
            user=alice, label="Rent", merchant="Landlord", amount=Decimal("1000.00"),
            start_date=date(2026, 7, 1),
        )  # fmt: skip
        RecurringExpense.objects.create(
            user=alice, label="Phone", amount=Decimal("45.00"), start_date=date(2026, 7, 20)
        )
        result = trends.projection(alice, OCT, TODAY)
        assert result.is_current and result.days_left == 17
        assert result.spent == Decimal("1050.00")
        assert [(b.expense.label, b.day) for b in result.bills] == [("Phone", date(2026, 10, 20))]
        assert result.pace == Decimal("10.00") and result.pace_days == 92
        assert result.total == Decimal("1050.00") + Decimal("45.00") + Decimal("170.00")
        assert result.actual[0] == Decimal("1000.00")
        assert result.actual[13] == Decimal("1050.00") and result.actual[14] is None
        assert result.projected[12] is None and result.projected[13] == Decimal("1050.00")
        assert result.projected[19] == Decimal("1050.00") + 6 * Decimal("10.00") + 45
        assert result.projected[-1] == result.total
        assert result.planned == Decimal("1045.00")
        assert result.over_plan and result.plan_difference == Decimal("220.00")

    def test_a_bill_posted_early_is_not_still_due(self, alice, category, buy):
        RecurringExpense.objects.create(
            user=alice, label="Gym", amount=Decimal("30.00"), start_date=date(2026, 9, 16)
        )
        buy("-30.00", category("Health"), date(2026, 10, 12), "Gym")
        assert trends.projection(alice, OCT, TODAY).bills == []

    def test_pace_starts_with_the_first_transaction(self, alice, category, buy):
        buy("-280.00", category("Dining"), date(2026, 9, 3))  # 28 days before the month
        result = trends.projection(alice, OCT, TODAY)
        assert (result.pace, result.pace_days) == (Decimal("10.00"), 28)
        assert result.ready and result.pace_since is None

    def test_a_short_history_counts_up_to_today(self, alice, category, buy):
        buy("-90.00", category("Dining"), date(2026, 9, 10))
        buy("-85.00", category("Groceries"), date(2026, 10, 5))
        result = trends.projection(alice, OCT, TODAY)
        # $175 over the 35 days to 14 October, not $90 over September's 21.
        assert (result.pace, result.pace_days) == (Decimal("5.00"), 35)
        assert result.pace_since == date(2026, 9, 10)
        assert result.total == Decimal("85.00") + 17 * Decimal("5.00")

    def test_a_few_days_of_history_project_nothing(self, alice, category, buy):
        buy("-25.04", category("Groceries"), date(2026, 9, 28))
        buy("-323.73", category("Groceries"), date(2026, 10, 10))
        result = trends.projection(alice, OCT, TODAY)
        assert not result.ready and result.pace_days == 0
        assert result.spent == Decimal("323.73")
        assert all(value is None for value in result.projected)
        # On the month's last day there's nothing left to project.
        assert trends.projection(alice, OCT, date(2026, 10, 31)).ready

    def test_no_history(self, alice):
        result = trends.projection(alice, OCT, TODAY)
        assert (result.pace, result.pace_days, result.total) == (0, 0, 0)
        assert not result.has_data and result.planned is None

    def test_plan_from_budgets(self, alice, category):
        Budget.objects.create(
            user=alice, category=category("Groceries"), amount=Decimal("400.00"),
            start_date=date(2026, 1, 1),
        )  # fmt: skip
        result = trends.projection(alice, OCT, TODAY)
        assert result.planned == Decimal("400.00") and not result.over_plan

    def test_a_past_month_is_its_actual_spending(self, alice, category, buy):
        buy("-80.00", category("Dining"), date(2026, 9, 30))
        result = trends.projection(alice, month_containing(date(2026, 9, 1)), TODAY)
        assert result.is_past and result.total == Decimal("80.00")
        assert result.bills == [] and result.actual[-1] == Decimal("80.00")
        assert all(value is None for value in result.projected)

    def test_a_future_month_has_nothing_yet(self, alice):
        result = trends.projection(alice, month_containing(date(2026, 11, 1)), TODAY)
        assert result.actual == [None] * 30 and result.total == 0
