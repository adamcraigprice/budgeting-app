from decimal import Decimal

import pytest

from apps.core.templatetags.money import money


@pytest.mark.parametrize(
    ("value", "shown"),
    [
        (Decimal("1200"), "1,200.00"),
        (Decimal("-25.1"), "-25.10"),
        (Decimal("1234567.89"), "1,234,567.89"),
        (None, ""),
    ],
)
def test_money_filter(value, shown):
    assert money(value) == shown


@pytest.mark.parametrize(
    ("value", "shown"),
    [(Decimal("1200"), "$1,200.00"), (Decimal("-25.1"), "−$25.10"), (None, "")],
)
def test_signed_money_filter(value, shown):
    from apps.core.templatetags.money import signed_money

    assert signed_money(value) == shown
