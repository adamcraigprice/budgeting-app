"""Validators shared by apps."""

import re
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.utils import timezone

# Five or more digits in a row, or a card number written in groups of four.
ACCOUNT_NUMBER_SHAPE = re.compile(r"\d{5,}|\d{4}[ -]\d{4}[ -]\d{4}")


def no_account_numbers(value):
    """Keeps full account, card, transit and institution numbers out of free-text fields."""
    if value and ACCOUNT_NUMBER_SHAPE.search(value):
        raise ValidationError(
            "Don't enter account or card numbers here. The last 4 digits are enough.",
            code="account_number",
        )


YEAR = timedelta(days=366)
OLDEST = 50  # years


def plausible_date(day):
    """For a date someone types: refuses a year that must be a slip (2062 for 2026, or 0026),
    with a year ahead left for post-dated entries."""
    today = timezone.localdate()
    years = abs(day.year - today.year)
    if day > today + YEAR:
        raise ValidationError(f"That's {years} years from now. Check the year.", code="far_date")
    if years > OLDEST and day < today:
        raise ValidationError(f"That's {years} years ago. Check the year.", code="far_date")


def not_in_the_future(day):
    """For a date something was already true on, such as a balance's."""
    if day > timezone.localdate():
        raise ValidationError(
            "That day hasn't come yet. Use today or an earlier date.", code="future_date"
        )
