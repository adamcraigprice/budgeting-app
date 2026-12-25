import json
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command

from apps.banking import services as banking
from apps.core.audit import Actor
from apps.core.models import AuditEvent
from apps.transactions import services
from apps.transactions.models import Category, MerchantRule, Transaction
from apps.users.models import User

from .conftest import add, category


def test_new_users_get_the_default_categories(alice):
    names = set(Category.objects.for_user(alice).values_list("name", flat=True))
    assert names == {name for name, _, _ in services.DEFAULT_CATEGORIES}
    assert category(alice, "Pay").kind == "income"
    assert category(alice, "Transfer").kind == "transfer"
    events = AuditEvent.objects.for_user(alice).filter(object_type="transactions.category")
    assert {e.actor_type for e in events} == {"system"}
    assert len(events) == len(names)


def test_the_default_categories_are_saved_together(db, django_assert_max_num_queries):
    """A query for each would make a sign-up slower for a new address than for a taken one."""
    with django_assert_max_num_queries(10):
        User.objects.create_user(email="new@example.com")
    assert Category.objects.count() == len(services.DEFAULT_CATEGORIES)


def test_seed_command_only_fills_users_without_categories(alice):
    Category.objects.filter(user=alice, name="Rent").delete()
    User.objects.bulk_create([User(email="old@example.com")])  # bulk_create skips the signal
    old = User.objects.get(email="old@example.com")
    call_command("seed_default_categories")
    assert Category.objects.filter(user=old).count() == len(services.DEFAULT_CATEGORIES)
    assert not Category.objects.filter(user=alice, name="Rent").exists()


def test_create_uses_the_account_currency_and_sign_for_kind(alice):
    usd = banking.create_account(Actor.for_user(alice), name="US", type="savings", currency="USD")
    spent = add(alice, usd, amount="-4.25")
    received = add(alice, usd, "Employer", "2000.00")
    assert (spent.currency, spent.kind, spent.category) == ("USD", "expense", None)
    assert received.kind == "income"


def test_choosing_a_category_teaches_the_rule(alice, chequing):
    dining = category(alice, "Dining")
    first = add(alice, chequing, "Pizza Nova", category=dining)
    assert (first.category_source, first.kind) == ("user", "expense")
    later = add(alice, chequing, "  PIZZA nova ")
    assert (later.category, later.category_source) == (dining, "learned")


def test_recategorize_once_and_it_is_remembered(alice, chequing):
    groceries = category(alice, "Groceries")
    old = add(alice, chequing, "Costco")
    services.recategorize(Actor.for_user(alice), old, groceries)
    old.refresh_from_db()
    assert (old.category, old.category_source) == (groceries, "user")
    rule = MerchantRule.objects.get(user=alice)
    assert (rule.merchant_key, rule.category) == ("costco", groceries)
    assert add(alice, chequing, "COSTCO").category == groceries

    shopping = category(alice, "Shopping")
    services.recategorize(Actor.for_user(alice), old, shopping)
    assert MerchantRule.objects.get(user=alice).category == shopping
    assert add(alice, chequing, "Costco").category == shopping


def test_uncategorizing_forgets_the_rule(alice, chequing):
    transaction = add(alice, chequing, category=category(alice, "Dining"))
    services.recategorize(Actor.for_user(alice), transaction, None)
    assert transaction.category_source == "" and transaction.kind == "expense"
    assert not MerchantRule.objects.exists()


def test_archived_categories_stop_rules(alice, chequing):
    dining = category(alice, "Dining")
    add(alice, chequing, category=dining)
    services.set_category_archived(Actor.for_user(alice), dining, True)
    assert add(alice, chequing).category is None


def test_apply_to_similar_skips_my_own_choices(alice, chequing, visa):
    dining, travel = category(alice, "Dining"), category(alice, "Travel")
    mine = add(alice, chequing, "Starbucks", category=travel)  # set by me, stays
    plain = add(alice, visa, "starbucks")  # learned Travel
    uncategorized = add(alice, chequing, "Starbucks ")
    Transaction.objects.filter(pk=uncategorized.pk).update(category=None, category_source="")
    other = add(alice, chequing, "Tim Hortons")
    services.recategorize(Actor.for_user(alice), plain, dining)

    assert set(services.similar_transactions(plain)) == {uncategorized}
    assert services.apply_category_to_similar(Actor.for_user(alice), plain) == 1
    uncategorized.refresh_from_db()
    mine.refresh_from_db()
    other.refresh_from_db()
    assert (uncategorized.category, uncategorized.category_source) == (dining, "learned")
    assert mine.category == travel and other.category is None


def test_update_recomputes_kind_and_learns(alice, chequing):
    transaction = add(alice, chequing, "Refund desk", "-20.00")
    services.update_transaction(
        Actor.for_user(alice),
        transaction,
        amount=Decimal("20.00"),
        category=category(alice, "Refunds"),
    )
    transaction.refresh_from_db()
    assert (transaction.kind, transaction.category_source) == ("income", "user")
    assert MerchantRule.objects.get(user=alice).merchant_key == "refund desk"


def test_imported_rows_keep_date_amount_and_account(alice, chequing, visa):
    transaction = add(alice, chequing)
    Transaction.objects.filter(pk=transaction.pk).update(source="import")
    transaction.refresh_from_db()
    actor = Actor.for_user(alice)
    with pytest.raises(ValidationError, match="keep their date"):
        services.update_transaction(actor, transaction, amount=Decimal("-1"))
    with pytest.raises(ValidationError, match="keep their date"):
        services.update_transaction(actor, transaction, account=visa)
    services.update_transaction(actor, transaction, merchant_name="Pizza Nova Queen St")
    with pytest.raises(ValidationError, match="undoing the import"):
        services.delete_transaction(actor, transaction)


def test_mark_transfer_with_its_other_half(alice, chequing, visa):
    payment = add(alice, chequing, "Visa payment", "-500.00", day=10)
    received = add(alice, visa, "Payment received", "500.00", day=11)
    services.mark_transfer(Actor.for_user(alice), payment, received)
    payment.refresh_from_db()
    received.refresh_from_db()
    transfer = category(alice, "Transfer")
    for half, other in ((payment, received), (received, payment)):
        assert (half.kind, half.category, half.transfer_pair) == ("transfer", transfer, other)

    services.unmark_transfer(Actor.for_user(alice), payment)
    payment.refresh_from_db()
    received.refresh_from_db()
    assert (payment.kind, payment.category, payment.transfer_pair) == ("expense", None, None)
    assert (received.kind, received.category, received.transfer_pair) == ("income", None, None)


def test_mark_transfer_rejects_a_bad_other_half(alice, chequing, visa):
    payment = add(alice, chequing, "Visa payment", "-500.00")
    wrong = add(alice, visa, "Payment received", "400.00")
    with pytest.raises(ValidationError, match="opposite amount"):
        services.mark_transfer(Actor.for_user(alice), payment, wrong)


def test_mark_transfer_alone_recreates_a_deleted_transfer_category(alice, chequing):
    services.delete_category(Actor.for_user(alice), category(alice, "Transfer"))
    payment = add(alice, chequing, "To savings", "-100.00")
    services.mark_transfer(Actor.for_user(alice), payment)
    payment.refresh_from_db()
    assert (payment.kind, payment.category.name, payment.transfer_pair) == (
        "transfer",
        "Transfer",
        None,
    )


def test_leaving_the_transfer_category_unlinks_both_halves(alice, chequing, visa):
    payment = add(alice, chequing, "Visa payment", "-500.00")
    received = add(alice, visa, "Payment received", "500.00")
    services.mark_transfer(Actor.for_user(alice), payment, received)
    payment.refresh_from_db()
    services.recategorize(Actor.for_user(alice), payment, category(alice, "Fees & interest"))
    received.refresh_from_db()
    assert payment.transfer_pair is None and received.transfer_pair is None
    assert received.kind == "transfer"  # still a transfer, just unlinked


def test_changing_the_amount_unlinks_and_delete_leaves_the_other_half(alice, chequing, visa):
    actor = Actor.for_user(alice)
    payment = add(alice, chequing, "Visa payment", "-500.00")
    received = add(alice, visa, "Payment received", "500.00")
    services.mark_transfer(actor, payment, received)
    payment.refresh_from_db()
    services.update_transaction(actor, payment, amount=Decimal("-450.00"))
    received.refresh_from_db()
    assert received.transfer_pair is None

    services.mark_transfer(actor, received)
    services.mark_transfer(actor, payment)
    payment.refresh_from_db()
    assert payment.transfer_pair is None
    services.delete_transaction(actor, payment)
    assert Transaction.objects.filter(pk=received.pk).exists()


def test_delete_category_moves_transactions_rules_and_children(alice, chequing):
    actor = Actor.for_user(alice)
    dining, shopping = category(alice, "Dining"), category(alice, "Shopping")
    coffee = services.create_category(actor, name="Coffee", parent=dining)
    transaction = add(alice, chequing, category=dining)
    services.delete_category(actor, dining, move_to=shopping)
    transaction.refresh_from_db()
    coffee.refresh_from_db()
    assert transaction.category == shopping and transaction.category_source == "user"
    assert MerchantRule.objects.get(user=alice).category == shopping
    assert coffee.parent is None
    assert not Category.objects.filter(pk=dining.pk).exists()


def test_delete_category_can_leave_transactions_uncategorized(alice, chequing):
    actor = Actor.for_user(alice)
    transaction = add(alice, chequing, category=category(alice, "Dining"))
    services.delete_category(actor, category(alice, "Dining"))
    transaction.refresh_from_db()
    assert (transaction.category, transaction.category_source) == (None, "")
    assert not MerchantRule.objects.exists()


def test_kind_locks_once_a_category_has_transactions(alice, chequing):
    actor = Actor.for_user(alice)
    dining = category(alice, "Dining")
    services.update_category(actor, dining, kind="income")
    services.update_category(actor, dining, kind="expense")
    add(alice, chequing, category=dining)
    with pytest.raises(ValidationError, match="kind can't change"):
        services.update_category(actor, dining, kind="income")


def test_duplicate_category_name_is_rejected(alice):
    with pytest.raises(ValidationError, match="already have"):
        services.create_category(Actor.for_user(alice), name="GROCERIES")


def test_audit_never_holds_notes(alice, chequing):
    transaction = add(alice, chequing, notes="Lunch with J. Smith")
    event = AuditEvent.objects.get(object_id=str(transaction.pk), action="create")
    assert event.changes["notes"] == {"changed": True}
    assert "Smith" not in json.dumps(event.changes)


def test_another_user_cannot_write(alice, bob, chequing):
    transaction = add(alice, chequing)
    bob_actor = Actor.for_user(bob)
    with pytest.raises(PermissionDenied):
        services.recategorize(bob_actor, transaction, category(bob, "Dining"))
    with pytest.raises(PermissionDenied):
        services.create_transaction(
            bob_actor, account=chequing, date=transaction.date, merchant_name="x", amount=1
        )
    with pytest.raises(PermissionDenied):
        services.mark_transfer(bob_actor, transaction)
    with pytest.raises(PermissionDenied):
        services.delete_category(bob_actor, category(alice, "Dining"))
    with pytest.raises(PermissionDenied):
        services.delete_category(
            Actor.for_user(alice), category(alice, "Dining"), category(bob, "Dining")
        )
