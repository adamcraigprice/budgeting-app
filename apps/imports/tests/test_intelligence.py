"""Import intelligence: category confidence, duplicates within an account and transfer matching,
through create_batch and confirm like the pages use them."""

import re
from datetime import date
from decimal import Decimal

import pytest

from apps.banking import services as banking
from apps.core.audit import Actor
from apps.imports import services
from apps.imports.forms import ReviewForm
from apps.imports.models import ImportRow
from apps.transactions import services as transactions
from apps.transactions.models import Category, MerchantRule, Transaction

BANK_HEADER = "First Bank Card,Transaction Type,Date Posted, Transaction Amount,Description"
CARD_HEADER = "Item #,Card #,Transaction Date,Posting Date,Transaction Amount,Description"


def bank_csv(*rows):
    """A BMO bank account file of (day in October 2026, amount, description) rows."""
    lines = [BANK_HEADER] + [
        f"'5000111122223333',DEBIT,202610{day:02d},{amount},{text}" for day, amount, text in rows
    ]
    return "\r\n".join(lines).encode()


def card_csv(*rows):
    """A BMO credit card file; amounts as the file has them (purchases positive)."""
    lines = [CARD_HEADER] + [
        f"{n},'5191000011112222',202610{day:02d},202610{day:02d},{amount},{text}"
        for n, (day, amount, text) in enumerate(rows, 1)
    ]
    return "\r\n".join(lines).encode()


def category(user, name):
    return Category.objects.get(user=user, name=name)


def rows_of(batch):
    return list(batch.rows.order_by("position"))


@pytest.fixture
def actor(alice):
    return Actor.for_user(alice)


def import_now(actor, account, data):
    batch = services.create_batch(actor, account, data)
    services.confirm_group(actor, batch.group)
    return batch


# --- categories and confidence ---


def test_built_in_rules_suggest_with_low_confidence(alice, actor, chequing):
    batch = services.create_batch(actor, chequing, bank_csv((1, "-12.34", "[DN]LOBLAWS 1234")))
    row = rows_of(batch)[0]
    assert (row.category, row.category_source, row.confidence) == (
        category(alice, "Groceries"),
        "rule",
        Decimal("0.70"),
    )
    assert row.is_low_confidence


def test_keeping_a_flagged_suggestion_teaches_the_rule(alice, actor, chequing):
    import_now(actor, chequing, bank_csv((1, "-12.34", "[DN]LOBLAWS 1234")))
    saved = Transaction.objects.get()
    assert (saved.category_source, saved.confidence) == ("rule", Decimal("0.70"))
    assert MerchantRule.objects.get(user=alice, merchant_key="loblaws").category == category(
        alice, "Groceries"
    )
    again = services.create_batch(actor, chequing, bank_csv((9, "-3.00", "[DN]LOBLAWS 99")))
    row = rows_of(again)[0]
    assert (row.category_source, row.confidence, row.is_low_confidence) == (
        "learned",
        Decimal("1.00"),
        False,
    )


def test_a_sure_suggestion_kept_teaches_nothing_new(alice, actor, chequing):
    transactions.learn_rule(actor, alice, "Acme Hardware", category(alice, "Shopping"))
    import_now(actor, chequing, bank_csv((1, "-5", "[DN]ACME HARDWARE")))
    assert MerchantRule.objects.filter(user=alice).count() == 1


# --- duplicates ---


def test_rows_already_imported_into_the_account_are_flagged(actor, chequing):
    first = import_now(
        actor,
        chequing,
        bank_csv((1, "-45.67", "[DN]PIZZA NOVA #123"), (2, "-10.00", "[DN]ACME HARDWARE")),
    )
    pizza = Transaction.objects.get(import_batch=first, merchant_name="Pizza Nova")
    overlapping = services.create_batch(
        actor,
        chequing,
        bank_csv(
            (2, "-10.00", "[DN]ACME HARDWARE"),
            (1, "-45.67", "[DN]PIZZA NOVA #123"),
            (3, "-45.67", "[DN]PIZZA NOVA #123"),
        ),  # fmt: skip
    )
    hardware, pizza_again, next_pizza = rows_of(overlapping)
    assert hardware.duplicate_of.merchant_name == "Acme Hardware"
    assert pizza_again.duplicate_of == pizza
    assert next_pizza.duplicate_of is None


def test_each_saved_transaction_is_matched_once(actor, chequing):
    import_now(actor, chequing, bank_csv((1, "-4.50", "[DN]BLUE BOTTLE")))
    batch = services.create_batch(
        actor, chequing, bank_csv((1, "-4.50", "[DN]BLUE BOTTLE"), (1, "-4.50", "[DN]BLUE BOTTLE"))
    )
    assert [row.is_duplicate for row in rows_of(batch)] == [True, False]


def test_a_matching_bank_text_counts_even_if_the_merchant_was_renamed(actor, chequing):
    import_now(actor, chequing, bank_csv((1, "-4.50", "[DN]BLUE BOTTLE")))
    transactions.update_transaction(
        actor, Transaction.objects.get(), merchant_name="My coffee place"
    )
    batch = services.create_batch(actor, chequing, bank_csv((1, "-4.50", "[DN]BLUE BOTTLE")))
    assert rows_of(batch)[0].is_duplicate


def test_a_manual_entry_with_the_same_merchant_counts(alice, actor, chequing):
    transactions.create_transaction(
        actor,
        account=chequing,
        date=date(2026, 10, 1),
        merchant_name="blue bottle",
        amount=Decimal("-4.50"),
    )
    batch = services.create_batch(actor, chequing, bank_csv((1, "-4.50", "[DN]BLUE BOTTLE")))
    assert rows_of(batch)[0].is_duplicate


def test_different_date_amount_or_account_is_not_a_duplicate(alice, actor, chequing):
    import_now(actor, chequing, bank_csv((1, "-4.50", "[DN]BLUE BOTTLE")))
    savings = banking.create_account(actor, name="Savings", type="savings")
    batch = services.create_batch(
        actor, chequing, bank_csv((2, "-4.50", "[DN]BLUE BOTTLE"), (1, "-4.75", "[DN]BLUE BOTTLE"))
    )
    elsewhere = services.create_batch(actor, savings, bank_csv((1, "-4.50", "[DN]BLUE BOTTLE")))
    assert not any(row.is_duplicate for row in rows_of(batch) + rows_of(elsewhere))


def test_rows_in_another_file_waiting_for_review_are_flagged(actor, chequing):
    first = services.create_batch(actor, chequing, bank_csv((1, "-4.50", "[DN]BLUE BOTTLE")))
    second = services.create_batch(
        actor, chequing, bank_csv((1, "-4.50", "[DN]BLUE BOTTLE")), group=first.group
    )
    assert rows_of(second)[0].duplicate_of_row == rows_of(first)[0]
    assert not rows_of(first)[0].is_duplicate


def test_duplicates_start_unticked_on_the_review(alice, actor, chequing):
    import_now(actor, chequing, bank_csv((1, "-4.50", "[DN]BLUE BOTTLE")))
    batch = services.create_batch(
        actor, chequing, bank_csv((1, "-4.50", "[DN]BLUE BOTTLE"), (2, "-4.50", "[DN]BLUE BOTTLE"))
    )
    duplicate, new = rows_of(batch)
    form = ReviewForm(user=alice, rows=[duplicate, new])
    assert form.fields[f"include_{duplicate.pk}"].initial is False
    assert form.fields[f"include_{new.pk}"].initial is True


def test_another_users_transactions_are_never_duplicates(alice, bob, chequing):
    theirs = banking.create_account(Actor.for_user(bob), name="Theirs", type="chequing")
    import_now(Actor.for_user(bob), theirs, bank_csv((1, "-4.50", "[DN]BLUE BOTTLE")))
    batch = services.create_batch(
        Actor.for_user(alice), chequing, bank_csv((1, "-4.50", "[DN]BLUE BOTTLE"))
    )
    assert not rows_of(batch)[0].is_duplicate


# --- transfers ---

PAYMENT = (3, "-500.00", "[CW]MASTERCARD PAYMENT")
RECEIVED = (4, "-500.00", "PAYMENT RECEIVED - THANK YOU")  # money in, as the card file says


def test_a_payment_matches_its_saved_other_half(alice, actor, chequing, mastercard):
    import_now(actor, chequing, bank_csv(PAYMENT))
    payment = Transaction.objects.get()
    batch = services.create_batch(actor, mastercard, card_csv(RECEIVED))
    row = rows_of(batch)[0]
    assert row.transfer_match == payment
    assert row.category.kind == "transfer"
    assert (row.category_source, row.confidence) == ("rule", None)

    services.confirm_group(actor, batch.group)

    received = Transaction.objects.get(account=mastercard)
    payment.refresh_from_db()
    assert received.transfer_pair == payment and payment.transfer_pair == received
    assert payment.kind == received.kind == "transfer"
    assert payment.category_source == received.category_source == "user"


def test_files_in_one_review_match_each_other(actor, chequing, mastercard):
    first = services.create_batch(actor, chequing, bank_csv(PAYMENT))
    second = services.create_batch(actor, mastercard, card_csv(RECEIVED), group=first.group)
    payment, received = rows_of(first)[0], rows_of(second)[0]
    assert received.transfer_match_row == payment
    assert payment.transfer_match_row == received
    assert payment.category.kind == received.category.kind == "transfer"

    services.confirm_group(actor, first.group)

    out = Transaction.objects.get(account=chequing)
    assert out.transfer_pair == Transaction.objects.get(account=mastercard)
    assert not ImportRow.objects.exists()


def test_picking_another_category_leaves_the_transfer_unlinked(alice, actor, chequing, mastercard):
    first = services.create_batch(actor, chequing, bank_csv(PAYMENT))
    second = services.create_batch(actor, mastercard, card_csv(RECEIVED), group=first.group)
    received = rows_of(second)[0]
    services.confirm_group(actor, first.group, categories={received.pk: category(alice, "Refunds")})
    assert not Transaction.objects.filter(transfer_pair__isnull=False).exists()
    assert Transaction.objects.get(account=mastercard).kind == "income"


def test_an_excluded_half_isnt_linked(actor, chequing, mastercard):
    first = services.create_batch(actor, chequing, bank_csv(PAYMENT))
    second = services.create_batch(actor, mastercard, card_csv(RECEIVED), group=first.group)
    services.confirm_group(actor, first.group, excluded=[rows_of(second)[0].pk])
    assert Transaction.objects.get().transfer_pair is None


def test_the_closest_date_wins_and_a_tie_matches_nothing(actor, chequing, mastercard):
    import_now(actor, chequing, bank_csv((1, "-500.00", "PAYMENT A"), (5, "-500.00", "PAYMENT B")))
    closer = services.create_batch(actor, mastercard, card_csv((4, "-500.00", "PAYMENT")))
    assert rows_of(closer)[0].transfer_match.merchant_name == "Payment B"
    services.discard_batch(actor, closer)
    tie = services.create_batch(actor, mastercard, card_csv((3, "-500.00", "PAYMENT")))
    assert not rows_of(tie)[0].has_transfer_match


def test_far_apart_or_unequal_amounts_dont_match(actor, chequing, mastercard):
    import_now(actor, chequing, bank_csv((1, "-500.00", "PAYMENT")))
    batch = services.create_batch(
        actor, mastercard, card_csv((7, "-500.00", "PAYMENT"), (2, "-499.99", "PAYMENT"))
    )
    assert not any(row.has_transfer_match for row in rows_of(batch))


def test_each_candidate_is_used_once(actor, chequing, mastercard):
    import_now(actor, chequing, bank_csv(PAYMENT))
    batch = services.create_batch(actor, mastercard, card_csv(RECEIVED, (5, "-500.00", "PAYMENT")))
    assert [row.has_transfer_match for row in rows_of(batch)] == [True, False]
    other = services.create_batch(actor, mastercard, card_csv((2, "-500.00", "PAYMENT")))
    assert not rows_of(other)[0].has_transfer_match  # already proposed in a pending review


def test_confirming_links_the_kind_of_transfer_the_user_marked_before(alice, actor, chequing):
    """The review leaves a tie alone; with the same two sides marked before, nothing is asked."""
    savings = banking.create_account(actor, name="Savings", type="savings")
    sent = "[CW] INTERAC E-TRANSFER SENT ALEX EXAMPLE"
    came = "[CK] INTERAC E-TRANSFER RECEIVED ALEX EXAMPLE"
    import_now(actor, chequing, bank_csv((1, "-500.00", sent)))
    import_now(actor, savings, bank_csv((1, "500.00", came)))
    import_now(actor, chequing, bank_csv((10, "-80.00", sent), (10, "-80.00", sent)))
    import_now(actor, savings, bank_csv((10, "80.00", came), (10, "80.00", came)))
    assert Transaction.objects.filter(transfer_pair__isnull=False).count() == 6


def test_transactions_the_user_categorized_arent_candidates(alice, actor, chequing, mastercard):
    import_now(actor, chequing, bank_csv((3, "-500.00", "[CW] INTERAC E-TRANSFER SENT JANE")))
    transactions.recategorize(actor, Transaction.objects.get(), category(alice, "Rent"))
    batch = services.create_batch(actor, mastercard, card_csv(RECEIVED))
    assert not rows_of(batch)[0].has_transfer_match


def test_rows_with_an_exact_learned_rule_arent_matched(alice, actor, chequing, mastercard):
    transactions.learn_rule(actor, alice, "E-transfer (sent)", category(alice, "Rent"))
    import_now(actor, mastercard, card_csv(RECEIVED))
    batch = services.create_batch(
        actor, chequing, bank_csv((3, "-500.00", "[CW] INTERAC E-TRANSFER SENT JANE"))
    )
    row = rows_of(batch)[0]
    assert not row.has_transfer_match
    assert row.category == category(alice, "Rent")


def test_duplicates_arent_matched(actor, chequing, mastercard):
    import_now(actor, mastercard, card_csv(RECEIVED))
    import_now(actor, chequing, bank_csv(PAYMENT))
    again = services.create_batch(actor, chequing, bank_csv(PAYMENT))
    row = rows_of(again)[0]
    assert row.is_duplicate and not row.has_transfer_match


def test_other_currencies_and_users_arent_candidates(alice, bob, actor, chequing):
    usd = banking.create_account(actor, name="USD", type="savings", currency="USD")
    theirs = banking.create_account(Actor.for_user(bob), name="Theirs", type="chequing")
    import_now(actor, usd, bank_csv((4, "500.00", "DEPOSIT")))
    import_now(Actor.for_user(bob), theirs, bank_csv((4, "500.00", "DEPOSIT")))
    batch = services.create_batch(actor, chequing, bank_csv(PAYMENT))
    assert not rows_of(batch)[0].has_transfer_match


def test_a_changed_other_half_is_left_alone_on_confirm(alice, actor, chequing, mastercard):
    import_now(actor, chequing, bank_csv(PAYMENT))
    batch = services.create_batch(actor, mastercard, card_csv(RECEIVED))
    transactions.recategorize(actor, Transaction.objects.get(), category(alice, "Shopping"))
    services.confirm_group(actor, batch.group)
    assert not Transaction.objects.filter(transfer_pair__isnull=False).exists()
    assert Transaction.objects.get(account=chequing).category == category(alice, "Shopping")


def test_discarding_a_file_gives_its_matches_their_suggestion_back(alice, actor, chequing):
    savings = banking.create_account(actor, name="Savings", type="savings")
    first = services.create_batch(actor, chequing, bank_csv((3, "-500.00", "[DN]PIZZA NOVA")))
    second = services.create_batch(
        actor, savings, bank_csv((3, "500.00", "DEPOSIT")), group=first.group
    )
    assert rows_of(first)[0].has_transfer_match
    services.discard_batch(actor, second)
    row = ImportRow.objects.get()
    assert row.transfer_match_row is None
    assert (row.category, row.category_source) == (category(alice, "Dining"), "rule")


def test_review_page_shows_the_flags(client, alice, actor, chequing, mastercard):
    import_now(actor, chequing, bank_csv(PAYMENT, (1, "-4.50", "[DN]BLUE BOTTLE")))
    batch = services.create_batch(actor, mastercard, card_csv(RECEIVED, (5, "12.34", "LOBLAWS")))
    duplicate = services.create_batch(actor, chequing, bank_csv((1, "-4.50", "[DN]BLUE BOTTLE")))
    client.force_login(alice)

    page = client.get(batch.group.get_absolute_url()).content.decode()
    assert "Transfer with Chequing on Oct 3" in page
    assert "Built-in match" in page

    page = client.get(duplicate.group.get_absolute_url()).content.decode()
    assert "Already imported" in page
    row = rows_of(duplicate)[0]
    checkbox = re.search(rf'<input[^>]*name="include_{row.pk}"[^>]*>', page).group()
    assert "checked" not in checkbox
