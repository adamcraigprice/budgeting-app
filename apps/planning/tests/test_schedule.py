from datetime import date

import pytest

from apps.planning.schedule import Frequency, dates_between

OCT = (date(2026, 10, 1), date(2026, 10, 31))


def test_once_only_on_its_date():
    assert dates_between(Frequency.ONCE, date(2026, 10, 9), None, *OCT) == [date(2026, 10, 9)]
    assert dates_between(Frequency.ONCE, date(2026, 9, 9), None, *OCT) == []


def test_biweekly_counts_from_the_start_date_and_can_pay_three_times():
    found = dates_between(Frequency.BIWEEKLY, date(2026, 9, 4), None, *OCT)
    assert found == [date(2026, 10, 2), date(2026, 10, 16), date(2026, 10, 30)]


def test_weekly_starts_mid_month():
    found = dates_between(Frequency.WEEKLY, date(2026, 10, 20), None, *OCT)
    assert found == [date(2026, 10, 20), date(2026, 10, 27)]


def test_monthly_uses_the_last_day_of_a_short_month():
    span = (date(2026, 1, 1), date(2026, 4, 30))
    found = dates_between(Frequency.MONTHLY, date(2026, 1, 31), None, *span)
    assert found == [date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 31), date(2026, 4, 30)]


@pytest.mark.parametrize(
    ("start", "expected"),
    [(date(2026, 1, 1), [1, 16]), (date(2026, 1, 20), [5, 20]), (date(2026, 1, 15), [15, 30])],
)
def test_semimonthly_pays_twice(start, expected):
    found = dates_between(Frequency.SEMIMONTHLY, start, None, *OCT)
    assert [d.day for d in found] == expected


def test_semimonthly_in_february():
    feb = (date(2026, 2, 1), date(2026, 2, 28))
    found = dates_between(Frequency.SEMIMONTHLY, date(2026, 1, 15), None, *feb)
    assert found == [date(2026, 2, 15), date(2026, 2, 28)]


def test_yearly_and_leap_day():
    span = (date(2026, 1, 1), date(2029, 12, 31))
    found = dates_between(Frequency.YEARLY, date(2028, 2, 29), None, *span)
    assert found == [date(2028, 2, 29), date(2029, 2, 28)]


def test_end_date_is_included_and_stops_payments():
    found = dates_between(Frequency.MONTHLY, date(2026, 1, 15), date(2026, 10, 15), *OCT)
    assert found == [date(2026, 10, 15)]
    assert dates_between(Frequency.MONTHLY, date(2026, 1, 15), date(2026, 10, 14), *OCT) == []
