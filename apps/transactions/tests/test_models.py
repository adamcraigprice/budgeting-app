from datetime import date

import pytest
from django.core.exceptions import ValidationError
from django.db import connection

from apps.banking.models import Account
from apps.transactions.models import Category, Transaction, merchant_key, transfer_candidates

from .conftest import add, category


def test_merchant_key_ignores_case_and_spacing():
    assert merchant_key("  Tim   HORTONS ") == merchant_key("tim hortons") == "tim hortons"
    assert merchant_key("") == ""


def test_category_names_are_unique_per_user_ignoring_case(alice, bob):
    with pytest.raises(ValidationError, match="already have a category"):
        Category(user=alice, name="dining").full_clean()
    Category(user=bob, name="Dining out").full_clean()  # another user's names don't count


@pytest.mark.parametrize(
    ("parent_name", "kind", "message"),
    [
        ("Pay", "expense", "same kind"),
        ("Transfer", "transfer", None),
    ],
)
def test_subcategory_kind_matches_parent(alice, parent_name, kind, message):
    child = Category(user=alice, name="Sub", kind=kind, parent=category(alice, parent_name))
    if message:
        with pytest.raises(ValidationError, match=message):
            child.full_clean()
    else:
        child.full_clean()


def test_subcategories_go_one_level_deep(alice):
    dining = category(alice, "Dining")
    coffee = Category.objects.create(user=alice, name="Coffee", parent=dining)
    with pytest.raises(ValidationError, match="one level"):
        Category(user=alice, name="Espresso", parent=coffee).full_clean()
    dining.parent = category(alice, "Shopping")
    with pytest.raises(ValidationError, match="subcategories of its own"):
        dining.full_clean()


def test_parent_must_be_my_own(alice, bob):
    with pytest.raises(ValidationError, match="your own"):
        Category(user=alice, name="Sub", parent=category(bob, "Dining")).full_clean()


def test_tree_order_puts_children_under_their_parent(alice):
    dining = category(alice, "Dining")
    Category.objects.create(user=alice, name="Coffee", parent=dining)
    names = [str(c) for c in Category.objects.for_user(alice).in_tree_order()]
    assert names.index("Dining") + 1 == names.index("Dining › Coffee")
    assert names.index("Car") < names.index("Dining") < names.index("Education")


def test_transaction_checks_owner_and_currency(alice, bob, chequing):
    usd = Account.objects.create(user=alice, name="USD", type="savings", currency="USD")
    fields = {"date": date(2026, 10, 1), "amount": "-1", "merchant_name": "X", "kind": "expense"}
    with pytest.raises(ValidationError) as error:
        Transaction(user=bob, account=chequing, **fields).full_clean()
    assert "account" in error.value.message_dict
    with pytest.raises(ValidationError) as error:
        Transaction(user=alice, account=usd, currency="CAD", **fields).full_clean()
    assert "currency" in error.value.message_dict
    with pytest.raises(ValidationError) as error:
        Transaction(
            user=alice, account=chequing, category=category(bob, "Dining"), **fields
        ).full_clean()
    assert "category" in error.value.message_dict


@pytest.mark.parametrize("merchant", ["Payment 4520123456789012", "Transfer to 0012345"])
def test_account_numbers_are_rejected_in_merchant_names(alice, chequing, merchant):
    transaction = Transaction(
        user=alice, account=chequing, date=date(2026, 10, 1), amount="-1", kind="expense"
    )
    transaction.merchant_name = merchant
    with pytest.raises(ValidationError) as error:
        transaction.full_clean()
    assert "merchant_name" in error.value.message_dict


def test_notes_and_description_are_encrypted_at_rest(alice, chequing):
    transaction = add(alice, chequing, notes="Dinner with J. Smith")
    Transaction.objects.filter(pk=transaction.pk).update(raw_description="E-TRANSFER J SMITH")
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT notes, raw_description, merchant_key FROM transactions_transaction"
            " WHERE id = %s",
            [transaction.pk.hex],
        )
        notes, raw, key = cursor.fetchone()
    assert "Smith" not in notes and "SMITH" not in raw
    assert key == "pizza nova"
    stored = Transaction.objects.get(pk=transaction.pk)
    assert (stored.notes, stored.raw_description) == ("Dinner with J. Smith", "E-TRANSFER J SMITH")


def test_transfer_pair_is_in_another_account(alice, chequing):
    first = add(alice, chequing)
    second = add(alice, chequing, amount="12.50")
    first.transfer_pair = second
    with pytest.raises(ValidationError, match="another account"):
        first.full_clean()


def test_transfer_candidates(alice, bob, chequing, visa):
    from apps.banking import services as banking
    from apps.core.audit import Actor

    payment = add(alice, chequing, "Visa payment", "-500.00", day=10)
    match = add(alice, visa, "Payment received", "500.00", day=12)
    add(alice, visa, "Too late", "500.00", day=16)
    add(alice, visa, "Wrong amount", "499.99", day=10)
    add(alice, chequing, "Same account", "500.00", day=10)
    bobs = banking.create_account(Actor.for_user(bob), name="Bob", type="chequing")
    add(bob, bobs, "Bob's", "500.00", day=10)
    assert list(transfer_candidates(payment)) == [match]


def test_a_plaid_transaction_id_is_saved_once_per_account(alice, chequing, visa):
    fields = {
        "user": alice,
        "date": date(2026, 10, 1),
        "amount": -5,
        "currency": "CAD",
        "merchant_name": "Coffee",
        "kind": "expense",
        "source": "plaid",
    }
    Transaction.objects.create(account=chequing, plaid_transaction_id="txn-1", **fields)
    with pytest.raises(ValidationError, match="one_transaction_per_plaid_id"):
        Transaction(account=chequing, plaid_transaction_id="txn-1", **fields).full_clean()
    Transaction(account=visa, plaid_transaction_id="txn-1", **fields).full_clean()
    # Rows without a Plaid ID never clash.
    Transaction.objects.create(account=chequing, **fields)
    Transaction(account=chequing, **fields).full_clean()
