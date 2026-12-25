from datetime import date
from decimal import Decimal

import pytest

from apps.budgets.periods import Period, Span, convert


def test_week_runs_monday_to_sunday():
    span = Span.containing(Period.WEEKLY, date(2026, 10, 23))  # a Friday
    assert (span.start, span.end) == (date(2026, 10, 19), date(2026, 10, 25))
    assert Span.containing(Period.WEEKLY, date(2026, 10, 19)) == span
    assert Span.containing(Period.WEEKLY, date(2026, 10, 25)) == span
    assert span.label == "Oct 19 – 25, 2026"


def test_week_across_months_and_years():
    assert Span.containing(Period.WEEKLY, date(2026, 11, 1)).label == "Oct 26 – Nov 1, 2026"
    span = Span.containing(Period.WEEKLY, date(2027, 1, 1))
    assert (span.start, span.end) == (date(2026, 12, 28), date(2027, 1, 3))
    assert span.label == "Dec 28, 2026 – Jan 3, 2027"


def test_month_ends_and_leap_years():
    assert Span.containing(Period.MONTHLY, date(2028, 2, 10)).end == date(2028, 2, 29)
    assert Span.containing(Period.MONTHLY, date(2027, 2, 10)).end == date(2027, 2, 28)
    span = Span.containing(Period.MONTHLY, date(2026, 12, 31))
    assert (span.start, span.label) == (date(2026, 12, 1), "December 2026")
    assert span.next().start == date(2027, 1, 1)
    assert span.previous() == Span.containing(Period.MONTHLY, date(2026, 11, 5))


def test_day_navigation_and_label():
    span = Span.containing(Period.DAILY, date(2026, 3, 1))
    assert span.previous().start == date(2026, 2, 28)
    assert span.label == "Sun, Mar 1, 2026"
    assert date(2026, 3, 1) in span and date(2026, 3, 2) not in span


def test_relative_name():
    today_week = Span.containing(Period.WEEKLY, date.today())
    assert today_week.relative_name == "this week"
    assert today_week.previous().relative_name is None


OCTOBER_23 = date(2026, 10, 23)


@pytest.mark.parametrize(
    ("amount", "from_period", "to_period", "expected"),
    [
        ("300.00", Period.MONTHLY, Period.WEEKLY, "69.04"),
        ("300.00", Period.MONTHLY, Period.DAILY, "9.86"),
        ("20.00", Period.DAILY, Period.WEEKLY, "140.00"),
        ("20.00", Period.DAILY, Period.MONTHLY, "620.00"),
        ("100.00", Period.WEEKLY, Period.MONTHLY, "442.86"),
        ("70.00", Period.WEEKLY, Period.DAILY, "10.00"),
        ("250.00", Period.WEEKLY, Period.WEEKLY, "250.00"),
    ],
)
def test_convert(amount, from_period, to_period, expected):
    span = Span.containing(to_period, OCTOBER_23)
    assert convert(Decimal(amount), from_period, span) == Decimal(expected)
