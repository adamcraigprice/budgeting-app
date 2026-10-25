import pytest
from django.core.exceptions import ValidationError
from django.db import connection

from apps.planning.models import IncomePeriod, RecurringExpense
from apps.transactions.models import Category


def test_end_before_start_is_invalid(alice):
    income = IncomePeriod(
        user=alice, label="Co-op", amount="10", start_date="2026-05-01", end_date="2026-04-30"
    )
    with pytest.raises(ValidationError) as error:
        income.full_clean()
    assert "end_date" in error.value.message_dict


def test_amount_must_be_positive(alice):
    with pytest.raises(ValidationError):
        IncomePeriod(user=alice, label="Job", amount="0").full_clean()


def test_label_rejects_account_numbers(alice):
    with pytest.raises(ValidationError):
        RecurringExpense(user=alice, label="Rent 1234567890123", amount="5").full_clean()


def test_expense_category_must_be_mine_and_an_expense(alice, bob):
    pay = Category.objects.get(user=alice, name="Pay")
    bobs = Category.objects.get(user=bob, name="Rent")
    for category, message in ((pay, "expense category"), (bobs, "your own")):
        with pytest.raises(ValidationError) as error:
            RecurringExpense(user=alice, label="X", amount="1", category=category).full_clean()
        assert message in error.value.message_dict["category"][0]


def test_labels_are_encrypted_at_rest(alice):
    RecurringExpense.objects.create(user=alice, label="Secret landlord", amount="5", merchant="Bob")
    with connection.cursor() as cursor:
        cursor.execute("SELECT label, merchant FROM planning_recurringexpense")
        label, merchant = cursor.fetchone()
    assert "Secret" not in label and merchant != "Bob"


def test_deleting_a_category_keeps_the_expense(alice):
    rent = Category.objects.get(user=alice, name="Rent")
    expense = RecurringExpense.objects.create(user=alice, label="Rent", amount="5", category=rent)
    rent.delete()
    expense.refresh_from_db()
    assert expense.category is None


def test_one_tuition_row_per_year(alice, bob):
    from apps.planning.models import TuitionYear

    TuitionYear.objects.create(user=alice, year=2026, tuition="100")
    TuitionYear(user=bob, year=2026, tuition="100").full_clean()  # another user's is fine
    with pytest.raises(ValidationError) as error:
        TuitionYear(user=alice, year=2026, tuition="5").full_clean()
    assert "already have tuition for this year" in str(error.value)


@pytest.mark.parametrize(
    "fields", [{"year": 1999}, {"year": 2101}, {"tuition": "-1"}, {"carried_forward": "-1"}]
)
def test_tuition_values_are_checked(alice, fields):
    from apps.planning.models import TuitionYear

    with pytest.raises(ValidationError):
        TuitionYear(user=alice, **{"year": 2026, "tuition": "1", **fields}).full_clean()
