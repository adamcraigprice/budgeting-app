import pytest
from django.core.exceptions import ValidationError

from apps.core.validators import no_account_numbers


@pytest.mark.parametrize("value", ["", "TFSA 2026", "Visa ending 1234", "Rent $1,500"])
def test_allows_ordinary_text(value):
    no_account_numbers(value)


@pytest.mark.parametrize(
    "value", ["acct 12345", "1234567890", "4520 1234 5678 9012", "4520-1234-5678-9012"]
)
def test_rejects_account_and_card_numbers(value):
    with pytest.raises(ValidationError):
        no_account_numbers(value)
