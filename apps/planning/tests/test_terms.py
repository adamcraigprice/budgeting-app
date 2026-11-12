"""Term plans, hand-worked. The school term runs Monday 4 January to Friday 30 April 2027 (117
days): rent $800 on the 4th of each month (4 payments), tuition $4,000 once on 4 January,
part-time pay $300 net every 2 weeks from 8 January (9 payments) and a $300 monthly groceries
budget (28/31 of it in January: $270.97)."""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from apps.budgets.models import Budget
from apps.budgets.periods import Period, Span
from apps.planning import terms
from apps.planning.models import IncomePeriod, RecurringExpense, Term
from apps.planning.plan import Planner
from apps.planning.runway import ProjectedMonth, Segment
from apps.transactions.models import Category
from apps.transactions.oneoffs import LeftOut

pytestmark = pytest.mark.django_db

BEFORE = date(2026, 10, 25)


@pytest.fixture
def school(alice):
    term = Term.objects.create(
        user=alice,
        kind="school",
        name="Winter 2027",
        start_date="2027-01-04",
        end_date="2027-04-30",
    )
    term.refresh_from_db()  # dates as dates
    rent = Category.objects.get(user=alice, name="Rent")
    RecurringExpense.objects.create(
        user=alice,
        label="Rent",
        amount="800",
        start_date="2027-01-04",
        end_date="2027-04-30",
        category=rent,
        term=term,
    )
    RecurringExpense.objects.create(
        user=alice, label="Tuition", amount="4000", frequency="once", start_date="2027-01-04"
    )
    IncomePeriod.objects.create(
        user=alice,
        label="Library job",
        amount="300",
        frequency="biweekly",
        start_date="2027-01-08",
        end_date="2027-04-30",
        term=term,
    )
    IncomePeriod.objects.create(
        user=alice,
        label="Fall co-op",
        amount="9999",
        start_date="2026-09-01",
        end_date="2026-12-31",
    )
    Budget.objects.create(
        user=alice,
        category=Category.objects.get(user=alice, name="Groceries"),
        amount="300",
        period="monthly",
        start_date="2026-01-01",
    )
    return term


def projection(liquid, today=BEFORE, months=()):
    return SimpleNamespace(
        ready=True,
        today=today,
        funds=SimpleNamespace(liquid=Decimal(liquid)),
        months=list(months),
        spending=SimpleNamespace(one_offs=LeftOut()),
    )


def plan(term, savings=None, today=BEFORE):
    planner = Planner(term.user)
    fake = None
    if savings is not None:
        # Savings stay flat until the term: one projected month holding the day before it.
        span = Span.containing(Period.MONTHLY, date(2027, 1, 3))
        fake = projection(
            savings,
            months=[
                ProjectedMonth(
                    Segment(span, span.start, Decimal("0"), Decimal("0")), Decimal(savings)
                )
            ],
        )
    return terms.plan_term(term, planner, today, fake)


def test_school_term_without_savings(school):
    result = plan(school)
    assert result.status == terms.Status.UPCOMING
    assert result.days == 117 and result.weeks == Decimal("16.7")
    assert result.income == Decimal("2700.00")
    assert result.fixed == Decimal("7200.00")
    assert result.budgeted == Decimal("1170.97")
    assert result.spending == Decimal("8370.97")
    assert result.left_over == Decimal("-5670.97") and result.shortfall == Decimal("5670.97")
    assert [(m.span.start.month, m.first.day, m.last.day) for m in result.months] == [
        (1, 4, 31),
        (2, 1, 28),
        (3, 1, 31),
        (4, 1, 30),
    ]
    assert [m.net for m in result.months] == [
        Decimal("-4470.97"),
        Decimal("-500.00"),
        Decimal("-500.00"),
        Decimal("-200.00"),
    ]
    assert result.savings_at_start is None and result.end_balance is None
    assert result.covered is None and result.weekly_allowance is None
    assert result.budgeted_per_week == Decimal("70.06")
    lines = {line.item.label: line for line in result.income_lines + result.expense_lines}
    assert set(lines) == {"Rent", "Tuition", "Library job"}  # the fall co-op ended before it
    assert lines["Library job"].payments == 9 and lines["Rent"].payments == 4
    assert {line.item.label for line in result.linked} == {"Rent", "Library job"}


def test_school_term_covered_by_savings(school):
    result = plan(school, savings="6000")
    assert result.savings_at_start == Decimal("6000")
    assert [m.balance for m in result.months] == [
        Decimal("1529.03"),
        Decimal("1029.03"),
        Decimal("529.03"),
        Decimal("329.03"),
    ]
    assert result.end_balance == Decimal("329.03") and result.covered is True
    assert result.runs_out is None
    # ($6,000 + $2,700 - $7,200) x 7 / 117 days
    assert result.weekly_allowance == Decimal("89.74")


def test_school_term_runs_out(school):
    result = plan(school, savings="5000")
    # $29.03 left on 1 March against $500 that month: 0.058 of 31 days, so 2 March.
    assert result.runs_out == date(2027, 3, 2) and result.covered is False
    assert result.end_balance == Decimal("-670.97")


def test_savings_below_zero_run_out_at_once(school):
    result = plan(school, savings="-10")
    assert result.runs_out == date(2027, 1, 4)


def test_term_under_way_counts_from_tomorrow(school):
    result = plan(school, today=date(2027, 3, 15))
    assert result.status == terms.Status.CURRENT and result.first == date(2027, 3, 16)
    # Pay on 19 March, 2, 16 and 30 April; rent on 4 April; budgets for 16/31 of March and April.
    assert result.income == Decimal("1200.00") and result.fixed == Decimal("800.00")
    assert result.budgeted == Decimal("454.84")  # 154.84 + 300.00


def test_past_term_has_no_savings(school):
    fake = projection("5000", today=date(2027, 5, 1))
    result = terms.plan_term(school, Planner(school.user), date(2027, 5, 1), fake)
    assert result.status == terms.Status.PAST and result.savings_at_start is None
    assert result.income == Decimal("2700.00")  # the whole term's plan


def test_last_day_counts_as_past(school):
    assert terms.status_of(school, date(2027, 4, 30)) == terms.Status.PAST
    assert terms.status_of(school, date(2027, 4, 29)) == terms.Status.CURRENT
    assert terms.status_of(school, date(2027, 1, 3)) == terms.Status.UPCOMING


def test_coop_gross_pay_counts_after_its_estimate(alice):
    term = Term.objects.create(
        user=alice, kind="coop", name="Summer co-op", start_date="2026-05-01", end_date="2026-08-31"
    )
    term.refresh_from_db()
    IncomePeriod.objects.create(
        user=alice,
        label="Co-op",
        kind="coop",
        amount="5000",
        basis="gross",
        start_date="2026-05-01",
        end_date="2026-08-31",
    )
    result = terms.plan_term(term, Planner(alice), date(2026, 1, 15))
    # $20,000 gross in 2026 nets $18,588.75 (test_netpay.py): $4,647.19 a payment.
    assert result.income == Decimal("18588.76")
    assert result.income_lines[0].total == Decimal("20000.00")
    assert result.left_over == Decimal("18588.76")


class TestSavingsOn:
    def result(self):
        october = Span.containing(Period.MONTHLY, date(2026, 10, 1))
        november = october.next()
        return projection(
            "6500",
            today=date(2026, 10, 15),
            months=[
                ProjectedMonth(
                    Segment(october, date(2026, 10, 16), Decimal("0"), Decimal("800")),
                    Decimal("5700"),
                ),
                ProjectedMonth(
                    Segment(november, november.start, Decimal("3000"), Decimal("1500")),
                    Decimal("7200"),
                ),
            ],
        )

    def test_today_and_before(self):
        assert terms.savings_on(self.result(), date(2026, 10, 15)) == Decimal("6500")
        assert terms.savings_on(self.result(), date(2026, 9, 1)) == Decimal("6500")

    def test_falls_evenly_within_a_month(self):
        assert terms.savings_on(self.result(), date(2026, 10, 16)) == Decimal("6450.00")
        assert terms.savings_on(self.result(), date(2026, 10, 31)) == Decimal("5700.00")
        assert terms.savings_on(self.result(), date(2026, 11, 10)) == Decimal("6200.00")

    def test_past_the_horizon_or_no_runway(self):
        assert terms.savings_on(self.result(), date(2026, 12, 1)) is None
        assert terms.savings_on(SimpleNamespace(ready=False), date(2026, 11, 1)) is None


def test_term_plans_order_and_previous_coop(alice, bob, school):
    coop = Term.objects.create(
        user=alice, kind="coop", name="Fall co-op", start_date="2026-09-01", end_date="2026-12-31"
    )
    Term.objects.create(
        user=bob, kind="coop", name="Bob's", start_date="2026-01-01", end_date="2026-02-01"
    )
    plans = terms.term_plans(alice, BEFORE)
    assert [p.term for p in plans] == [coop, school]
    assert plans[1].previous_coop.term == coop and plans[0].previous_coop is None
    assert terms.next_school_term(plans).term == school
    # The fall co-op is under way: 9999 on 1 Nov and 1 Dec from tomorrow.
    assert plans[0].status == terms.Status.CURRENT and plans[0].income == Decimal("19998.00")
    # No accounts, so no runway and no savings at the start.
    assert plans[1].savings_at_start is None
    assert terms.term_plans(bob, BEFORE)[0].term.name == "Bob's"


def test_no_terms(alice):
    assert terms.term_plans(alice, BEFORE) == []
    assert terms.next_school_term([]) is None
