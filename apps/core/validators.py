"""Validators shared by apps."""

import re

from django.core.exceptions import ValidationError

# Five or more digits in a row, or a card number written in groups of four.
ACCOUNT_NUMBER_SHAPE = re.compile(r"\d{5,}|\d{4}[ -]\d{4}[ -]\d{4}")


def no_account_numbers(value):
    """Keeps full account, card, transit and institution numbers out of free-text fields."""
    if value and ACCOUNT_NUMBER_SHAPE.search(value):
        raise ValidationError(
            "Don't enter account or card numbers here. Use the last 4 digits field.",
            code="account_number",
        )
