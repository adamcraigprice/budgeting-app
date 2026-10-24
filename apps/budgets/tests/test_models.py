from datetime import date

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError

from apps.budgets.models import Budget
from apps.budgets.periods import Period, Span
from apps.transactions.models import Category


def test_category_must_be_mine_and_an_expense(alice, bob, dining):
    with pytest.raises(ValidationError, match="your own"):
        Budget(user=bob, category=dining, amount="10").full_clean()
    pay = Category.objects.get(user=alice, name="Pay")
    with pytest.raises(ValidationError, match="expense categories"):
        Budget(user=alice, category=pay, amount="10").full_clean()


def test_amount_must_be_positive(alice, dining):
    with pytest.raises(ValidationError) as error:
        Budget(user=alice, category=dining, amount="0").full_clean()
    assert "amount" in error.value.message_dict


def test_one_budget_per_category(alice, dining):
    Budget.objects.create(user=alice, category=dining, amount="10")
    with pytest.raises(ValidationError, match="already has a budget"):
        Budget(user=alice, category=dining, amount="20").full_clean()
    with pytest.raises(IntegrityError):
        Budget.objects.create(user=alice, category=dining, amount="20")


def test_end_date_not_before_start(alice, dining):
    budget = Budget(
        user=alice,
        category=dining,
        amount="10",
        start_date=date(2026, 10, 5),
        end_date=date(2026, 10, 4),
    )
    with pytest.raises(ValidationError, match="before the start"):
        budget.full_clean()


def test_active_during(alice, dining):
    budget = Budget(
        user=alice,
        category=dining,
        amount="10",
        start_date=date(2026, 10, 15),
        end_date=date(2026, 11, 2),
    )
    month = Span.containing(Period.MONTHLY, date(2026, 10, 1))
    assert budget.is_active_during(month)
    assert budget.is_active_during(month.next())  # ends 2 November
    assert not budget.is_active_during(month.previous())
    assert not budget.is_active_during(Span.containing(Period.DAILY, date(2026, 11, 3)))
    budget.end_date = None
    assert budget.is_active_during(Span.containing(Period.MONTHLY, date(2030, 1, 1)))
