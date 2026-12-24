from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from django.template import Context, Template

from apps.core import dates
from apps.core.templatetags.money import in_currency

DAY = date(2026, 12, 4)


def test_templates_and_python_write_a_date_the_same_way():
    page = Template('{{ day }} | {{ day|date }} | {{ day|date:"MONTH_DAY_FORMAT" }} | {{ at }}')
    at = datetime(2026, 12, 24, 17, 5, tzinfo=UTC)
    assert page.render(Context({"day": DAY, "at": at})) == (
        "Dec 4, 2026 | Dec 4, 2026 | Dec 4 | Dec 24, 2026, 12:05 p.m."
    )
    assert (dates.full(DAY), dates.month_day(DAY)) == ("Dec 4, 2026", "Dec 4")


@pytest.mark.parametrize(
    ("end", "text"),
    [
        (date(2026, 12, 10), "Dec 4 – 10, 2026"),
        (date(2027, 1, 3), "Dec 4, 2026 – Jan 3, 2027"),
    ],
)
def test_a_stretch_of_days(end, text):
    assert dates.between(DAY, end) == text


def test_a_stretch_across_two_months():
    assert dates.between(date(2026, 9, 28), date(2026, 10, 4)) == "Sep 28 – Oct 4, 2026"


def test_an_amount_names_its_currency_only_when_it_isnt_canadian():
    assert in_currency(Decimal("1234.5"), "CAD") == "$1,234.50"
    assert in_currency(Decimal("-12"), "USD") == "−$12.00 USD"
    assert in_currency(None, "USD") == ""
