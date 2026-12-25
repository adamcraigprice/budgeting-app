from datetime import date

import pytest
from django.core.exceptions import ValidationError

from apps.core.validators import no_account_numbers, not_in_the_future, plausible_date


@pytest.mark.parametrize("value", ["", "TFSA 2026", "Visa ending 1234", "Rent $1,500"])
def test_allows_ordinary_text(value):
    no_account_numbers(value)


@pytest.mark.parametrize(
    "value", ["acct 12345", "1234567890", "4520 1234 5678 9012", "4520-1234-5678-9012"]
)
def test_rejects_account_and_card_numbers(value):
    with pytest.raises(ValidationError):
        no_account_numbers(value)


@pytest.fixture
def today(monkeypatch):
    monkeypatch.setattr("django.utils.timezone.localdate", lambda *args: date(2026, 12, 24))


@pytest.mark.parametrize(
    "day", [date(2026, 12, 24), date(2027, 12, 24), date(1976, 1, 1), date(2025, 1, 1)]
)
def test_allows_a_day_someone_could_mean(today, day):
    plausible_date(day)


@pytest.mark.parametrize(
    ("day", "message"),
    [
        (date(2062, 12, 20), "That's 36 years from now. Check the year."),
        (date(2090, 1, 1), "That's 64 years from now. Check the year."),
        (date(26, 12, 20), "That's 2000 years ago. Check the year."),
    ],
)
def test_refuses_a_mistyped_year(today, day, message):
    with pytest.raises(ValidationError) as error:
        plausible_date(day)
    assert error.value.messages == [message]


def test_a_day_that_has_not_come(today):
    not_in_the_future(date(2026, 12, 24))
    with pytest.raises(ValidationError, match="hasn't come yet"):
        not_in_the_future(date(2026, 12, 25))
