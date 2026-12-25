from datetime import date

import pytest

from apps.budgets.periods import Period, Span
from apps.transactions.coverage import covered_before, covers

NOVEMBER = Span.containing(Period.MONTHLY, date(2026, 11, 1))
WEEK = Span.containing(Period.WEEKLY, date(2026, 11, 2))  # a Monday


@pytest.mark.parametrize(
    ("first", "span", "covered"),
    [
        (date(2026, 11, 7), NOVEMBER, True),
        (date(2026, 11, 8), NOVEMBER, False),
        (date(2026, 11, 28), NOVEMBER, False),
        (date(2026, 11, 4), WEEK, True),  # the Wednesday
        (date(2026, 11, 5), WEEK, False),
        (date(2025, 1, 1), NOVEMBER, True),
        (None, NOVEMBER, False),
    ],
)
def test_covers(first, span, covered):
    assert covers(first, span) is covered


def test_covered_before_counts_back_to_the_first_transaction():
    december = NOVEMBER.next()
    assert covered_before(date(2026, 10, 3), december, 12) == [NOVEMBER.previous(), NOVEMBER]
    assert covered_before(date(2026, 1, 1), december, 1) == [NOVEMBER]
    assert covered_before(date(2026, 11, 28), december, 3) == []
    assert covered_before(None, december, 3) == []
