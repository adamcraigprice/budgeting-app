import itertools
from datetime import date
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError

from apps.core.audit import Actor
from apps.core.models import AuditEvent
from apps.transactions import labels, services
from apps.transactions.models import MerchantLabel, MerchantRule, Transaction

from .conftest import add, category

JANE_SENT = "[CW] INTERAC E-TRANSFER SENT JANE EXAMPLE"
JANE_RECEIVED = "[DS]INTERAC ETRNSFR RECEIVED JANE EXAMPLE"
JANE_WEALTHSIMPLE = "Received from Jane Example"
JOHN_SENT = "INTERAC E-TRANSFER SENT JOHN SAMPLE"
PLAID_IDS = itertools.count(1)


def synced(user, account, raw, amount, merchant=None):
    """A synced row with this bank text, its merchant cleaned as a sync would."""
    from apps.imports.cleaning import clean_merchant

    return services.create_synced_transaction(
        Actor.system(),
        account=account,
        plaid_transaction_id=f"p-{next(PLAID_IDS)}",
        date=date(2026, 10, 1),
        amount=Decimal(amount),
        pending=False,
        merchant_name=merchant or clean_merchant(raw, Decimal(amount)),
        raw_description=raw,
        category=None,
        category_source="",
    )


def reload(row):
    return Transaction.objects.get(pk=row.pk)


@pytest.fixture
def jane_rows(alice, chequing):
    return [
        synced(alice, chequing, JANE_SENT, "-1500"),
        synced(alice, chequing, JANE_RECEIVED, "250"),
        synced(alice, chequing, JANE_WEALTHSIMPLE, "25"),
    ]


def test_the_same_person_matches_across_wordings(jane_rows):
    hashes = {row.counterparty_hash for row in jane_rows}
    assert len(hashes) == 1 and "" not in hashes
    assert labels.counterparty_hash(JOHN_SENT) not in hashes
    assert labels.counterparty_hash("PIZZA NOVA") == ""


def test_set_label_renames_the_persons_rows_sent_and_received(alice, chequing, jane_rows):
    john = synced(alice, chequing, JOHN_SENT, "-40")
    renamed = synced(alice, chequing, JANE_SENT, "-10", merchant="Pizza night")
    label, count = services.set_label(Actor.for_user(alice), jane_rows[0], "Rent")
    assert count == 3
    assert [reload(row).merchant_name for row in jane_rows] == ["Rent", "Rent", "Rent"]
    assert reload(john).merchant_name == "E-transfer (sent)"
    # A merchant the user typed themselves stays.
    assert reload(renamed).merchant_name == "Pizza night"
    assert label.label == "Rent"
    assert label.counterparty_hash == jane_rows[0].counterparty_hash
    assert list(services.label_rows(label).order_by("amount")) == sorted(
        jane_rows, key=lambda row: row.amount
    )


def test_the_name_is_never_stored_or_audited(alice, jane_rows):
    services.set_label(Actor.for_user(alice), jane_rows[0], "Rent")
    label = MerchantLabel.objects.get()
    assert "jane" not in str(vars(label)).casefold()
    for event in AuditEvent.objects.all():
        assert "jane" not in str(event.changes).casefold()


def test_labelling_again_renames_the_label(alice, jane_rows):
    actor = Actor.for_user(alice)
    services.set_label(actor, jane_rows[0], "Rent")
    label, count = services.set_label(actor, jane_rows[1], "Landlord")
    assert MerchantLabel.objects.count() == 1
    assert (label.label, count) == ("Landlord", 3)
    assert {reload(row).merchant_name for row in jane_rows} == {"Landlord"}


def test_only_person_transfers_can_be_labelled(alice, chequing):
    row = synced(alice, chequing, "PIZZA NOVA #123", "-12")
    with pytest.raises(ValidationError):
        services.set_label(Actor.for_user(alice), row, "Rent")
    manual = add(alice, chequing)
    with pytest.raises(ValidationError):
        services.set_label(Actor.for_user(alice), manual, "Rent")


@pytest.mark.parametrize("text", ["", "   ", "E-transfer (sent)", "Transfer (received)"])
def test_label_text_is_checked(alice, jane_rows, text):
    with pytest.raises(ValidationError):
        services.set_label(Actor.for_user(alice), jane_rows[0], text)


def test_another_user_cannot_label(alice, bob, jane_rows):
    with pytest.raises(PermissionDenied):
        services.set_label(Actor.for_user(bob), jane_rows[0], "Rent")
    assert not MerchantLabel.objects.exists()


def test_rows_saved_before_labels_get_their_hash(alice, chequing, jane_rows):
    Transaction.objects.filter(pk=jane_rows[1].pk).update(counterparty_hash="")
    _, count = services.set_label(Actor.for_user(alice), jane_rows[0], "Rent")
    assert count == 3
    assert reload(jane_rows[1]).counterparty_hash == jane_rows[0].counterparty_hash


def test_a_category_set_once_is_learned_for_the_label(alice, jane_rows):
    actor = Actor.for_user(alice)
    services.set_label(actor, jane_rows[0], "Rent")
    services.recategorize(actor, reload(jane_rows[0]), category(alice, "Rent"))
    assert MerchantRule.objects.get(user=alice).merchant_key == "rent"
    assert services.similar_transactions(reload(jane_rows[0])).count() == 2


def test_rename_label_copies_its_rule(alice, jane_rows):
    actor = Actor.for_user(alice)
    label, _ = services.set_label(actor, jane_rows[0], "Rent")
    services.recategorize(actor, reload(jane_rows[0]), category(alice, "Rent"))
    count = services.rename_label(actor, label, "Rent Main St")
    assert count == 3
    assert {reload(row).merchant_name for row in jane_rows} == {"Rent Main St"}
    rules = dict(MerchantRule.objects.values_list("merchant_key", "category__name"))
    assert rules == {"rent": "Rent", "rent main st": "Rent"}


def test_delete_label_puts_the_wording_back(alice, jane_rows):
    actor = Actor.for_user(alice)
    label, _ = services.set_label(actor, jane_rows[0], "Rent")
    assert services.delete_label(actor, label) == 3
    assert [reload(row).merchant_name for row in jane_rows] == [
        "E-transfer (sent)",
        "E-transfer (received)",
        "Transfer (received)",
    ]
    assert not MerchantLabel.objects.exists()


def test_new_rows_take_the_label(alice, chequing, jane_rows):
    services.set_label(Actor.for_user(alice), jane_rows[0], "Rent")
    book = labels.LabelBook(alice)
    assert book.merchant(JANE_SENT, "E-transfer (sent)") == "Rent"
    assert book.merchant(JOHN_SENT, "E-transfer (sent)") == "E-transfer (sent)"
    assert book.merchant(JANE_SENT, "Pizza night") == "Pizza night"
    assert labels.LabelBook(chequing.user).labels  # loaded for the owner only


def test_labels_are_per_user(alice, bob, jane_rows):
    services.set_label(Actor.for_user(alice), jane_rows[0], "Rent")
    assert labels.LabelBook(bob).merchant(JANE_SENT, "E-transfer (sent)") == "E-transfer (sent)"
