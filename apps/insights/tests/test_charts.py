from datetime import date
from decimal import Decimal

import pytest

from apps.insights import charts
from apps.transactions.models import Category

OCTOBER = charts.month_containing(date(2026, 10, 14))

pytestmark = pytest.mark.django_db


def test_months_ending_counts_back_across_the_year():
    spans = charts.months_ending(charts.month_containing(date(2026, 3, 5)))
    assert len(spans) == 12
    assert spans[0].start == date(2025, 4, 1)
    assert spans[-1].start == date(2026, 3, 1)
    assert spans[-1].end == date(2026, 3, 31)


class TestCategoryBreakdown:
    def test_net_spending_per_top_level_category_largest_first(self, alice, category, txn):
        dining, groceries = category("Dining"), category("Groceries")
        coffee = Category.objects.create(user=alice, name="Coffee", parent=dining)
        txn("-30.00", dining)
        txn("-20.00", coffee)
        txn("-25.00", groceries)
        txn("5.00", groceries)  # a refund
        txn("-10.00")  # uncategorized

        result = charts.category_breakdown(alice, OCTOBER)

        assert [(s.name, s.amount) for s in result.slices] == [
            ("Dining", Decimal("50.00")),
            ("Groceries", Decimal("20.00")),
            ("Uncategorized", Decimal("10.00")),
        ]
        assert result.total == Decimal("80.00")
        assert [s.share for s in result.slices] == [
            Decimal("62.5"),
            Decimal("25.0"),
            Decimal("12.5"),
        ]
        assert [s.color for s in result.slices] == ["orange", "green", "none"]

    def test_only_this_months_expenses_count(self, alice, category, txn, usd, usd_rates):
        usd_rates({date(2026, 10, 14): "1.4"})
        dining = category("Dining")
        txn("-30.00", dining)
        txn("-99.00", dining, day=date(2026, 9, 30))
        txn("-99.00", dining, day=date(2026, 11, 1))
        txn("2000.00", category("Pay"))
        txn("-500.00", category("Transfer"))
        txn("-40.00", dining, account=usd)

        result = charts.category_breakdown(alice, OCTOBER)

        # 40 USD x 1.4 = 56 CAD
        assert [(s.name, s.amount) for s in result.slices] == [("Dining", Decimal("86.00"))]
        assert result.unconverted == 0

    def test_usd_rows_without_a_rate_are_counted_not_added(
        self, alice, category, txn, usd, valet_down
    ):
        dining = category("Dining")
        txn("-30.00", dining)
        txn("-40.00", dining, account=usd)
        result = charts.category_breakdown(alice, OCTOBER)
        assert [(s.name, s.amount) for s in result.slices] == [("Dining", Decimal("30.00"))]
        assert result.unconverted == 1

    def test_a_category_with_more_refunds_than_spending_is_left_out(self, alice, category, txn):
        txn("-10.00", category("Dining"))
        txn("15.00", category("Shopping"))
        result = charts.category_breakdown(alice, OCTOBER)
        assert [(s.name, s.share) for s in result.slices] == [("Dining", Decimal("100.0"))]
        # Out of the donut, not out of the month: the budgets tile counts it too (ISSUE-706).
        assert [(s.name, s.amount) for s in result.refunded] == [("Shopping", Decimal("-15.00"))]
        assert result.total == Decimal("-5.00")
        assert result.total == sum(s.amount for s in result.slices + result.refunded)

    def test_slices_link_to_their_transactions(self, alice, category, txn):
        dining = category("Dining")
        txn("-10.00", dining)
        txn("-5.00")
        slices = charts.category_breakdown(alice, OCTOBER).slices
        assert f"category={dining.pk}" in slices[0].url
        assert "start=2026-10-01" in slices[0].url and "end=2026-10-31" in slices[0].url
        assert "category=none" in slices[1].url

    def test_no_spending_has_no_slices(self, alice):
        result = charts.category_breakdown(alice, OCTOBER)
        assert result.slices == [] and result.total == Decimal("0.00")

    def test_other_users_rows_never_count(self, alice, bob, category, txn):
        from apps.banking.models import Account

        bobs = Account.objects.create(user=bob, name="Bob's", type="chequing")
        txn("-10.00", category("Dining"))
        txn("-99.00", Category.objects.get(user=bob, name="Dining"), account=bobs, user=bob)
        assert charts.category_breakdown(alice, OCTOBER).total == Decimal("10.00")


class TestSpendingOverTime:
    def test_monthly_amounts_per_category(self, alice, category, txn):
        dining, groceries = category("Dining"), category("Groceries")
        txn("-30.00", dining)
        txn("-12.00", dining, day=date(2026, 1, 31))
        txn("-50.00", groceries, day=date(2025, 11, 1))
        txn("-99.00", groceries, day=date(2025, 10, 31))  # 13 months back

        result = charts.spending_over_time(alice, OCTOBER)

        assert [s.start for s in result.spans][:2] == [date(2025, 11, 1), date(2025, 12, 1)]
        series = {s.name: s.amounts for s in result.series}
        assert list(series) == ["Groceries", "Dining"]  # most spending over the range first
        assert series["Groceries"][0] == Decimal("50.00")
        assert series["Dining"][2] == Decimal("12.00")
        assert series["Dining"][11] == Decimal("30.00")
        assert sum(series["Dining"]) == Decimal("42.00")

    def test_beyond_the_top_categories_the_rest_is_grouped(self, alice, txn):
        top = []
        for n in range(charts.TOP_CATEGORIES + 2):
            cat = Category.objects.create(user=alice, name=f"Cat {n}", color="blue")
            txn(f"-{100 - n}.00", cat)
            top.append(cat.name)
        txn("-1.00")  # uncategorized, the smallest

        result = charts.spending_over_time(alice, OCTOBER)

        names = [s.name for s in result.series]
        assert names == [*top[: charts.TOP_CATEGORIES], "Everything else"]
        other = result.series[-1]
        assert other.color == "other"
        assert other.amounts[-1] == Decimal("92.00") + Decimal("91.00") + Decimal("1.00")

    def test_no_grouped_series_when_everything_fits(self, alice, category, txn):
        txn("-10.00", category("Dining"))
        assert [s.name for s in charts.spending_over_time(alice, OCTOBER).series] == ["Dining"]

    def test_refund_only_category_is_grouped_not_its_own_line(self, alice, category, txn):
        txn("-10.00", category("Dining"))
        txn("4.00", category("Shopping"))
        series = charts.spending_over_time(alice, OCTOBER).series
        assert [s.name for s in series] == ["Dining", "Everything else"]
        assert series[1].amounts[-1] == Decimal("-4.00")

    def test_usd_rows_without_a_rate_are_counted_not_added(
        self, alice, category, txn, usd, valet_down
    ):
        txn("-10.00", category("Dining"), account=usd)
        result = charts.spending_over_time(alice, OCTOBER)
        assert result.series == [] and result.unconverted == 1

    def test_usd_rows_convert_in_their_own_month(self, alice, category, txn, usd, usd_rates):
        usd_rates({date(2026, 9, 1): "1.30", date(2026, 10, 14): "1.40"})
        dining = category("Dining")
        txn("-10.00", dining, day=date(2026, 9, 20), account=usd)
        txn("-10.00", dining, account=usd)
        [series] = charts.spending_over_time(alice, OCTOBER).series
        assert series.amounts[-2:] == [Decimal("13.00"), Decimal("14.00")]


class TestIncomeVsExpenses:
    def test_monthly_income_expenses_and_net(self, alice, category, txn, usd, usd_rates):
        usd_rates({date(2026, 10, 14): "1.3912"})
        txn("2000.00", category("Pay"))
        txn("-50.00", category("Pay"))  # a pay reversal
        txn("-300.00", category("Dining"))
        txn("20.00", category("Dining"))  # a refund
        txn("-500.00", category("Transfer"))
        txn("1000.00", category("Pay"), day=date(2026, 9, 15))
        txn("1000.00", category("Pay"), account=usd)

        result = charts.income_vs_expenses(alice, OCTOBER)

        assert len(result.spans) == 12
        # 1000 USD x 1.3912 = 1391.20 CAD
        assert result.income[-1] == Decimal("3341.20")
        assert result.expenses[-1] == Decimal("280.00")
        assert result.net[-1] == Decimal("3061.20")
        assert result.income[-2] == Decimal("1000.00")
        assert result.net[-2] == Decimal("1000.00")
        assert result.income[0] == Decimal("0.00")
        assert result.unconverted == 0
        assert result.has_data

    def test_no_rows_has_no_data(self, alice):
        assert not charts.income_vs_expenses(alice, OCTOBER).has_data

    def test_spending_more_than_income_gives_a_negative_net(self, alice, category, txn):
        txn("-80.00", category("Dining"))
        assert charts.income_vs_expenses(alice, OCTOBER).net[-1] == Decimal("-80.00")
