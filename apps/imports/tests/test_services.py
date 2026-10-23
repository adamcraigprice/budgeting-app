import hashlib
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.utils import timezone

from apps.banking import services as banking
from apps.core import cron, crypto
from apps.core.audit import Actor
from apps.core.models import AuditEvent
from apps.core.timebudget import TimeBudget
from apps.imports import services
from apps.imports.models import BatchStatus, ImportBatch, ImportRow
from apps.transactions import services as transactions
from apps.transactions.models import Category, MerchantRule, Transaction


def category(user, name):
    return Category.objects.get(user=user, name=name)


@pytest.fixture
def batch(alice, chequing, bmo_bank_csv):
    return services.create_batch(Actor.for_user(alice), chequing, bmo_bank_csv)


def rows_by_merchant(batch):
    return {row.merchant_name: row for row in batch.rows.all()}


# --- create_batch ---


def test_create_batch_saves_cleaned_rows(batch, bmo_bank_csv):
    assert batch.status == BatchStatus.PARSED
    assert batch.parser == "bmo_bank"
    assert batch.file_sha256 == hashlib.sha256(bmo_bank_csv).hexdigest()
    assert (batch.row_count, batch.skipped_count) == (6, 0)
    assert (batch.first_date, batch.last_date) == (date(2026, 10, 1), date(2026, 10, 6))
    merchants = [row.merchant_name for row in batch.rows.all()]
    assert merchants == [
        "PIZZA NOVA",
        "E-transfer (sent)",
        "PAYROLL DEPOSIT ACME CORP",
        "BILL PAYMENT ROGERS, ACCT",
        "E-transfer (received)",
        "LOBLAWS 1234 TORONTO ON",
    ]


def test_rows_keep_the_counterparty_only_in_the_encrypted_description(batch):
    row = rows_by_merchant(batch)["E-transfer (sent)"]
    assert row.raw_description == "[CW] INTERAC E-TRANSFER SENT JANE EXAMPLE"
    with connection.cursor() as cursor:
        cursor.execute("SELECT raw_description FROM imports_importrow WHERE id = %s", [row.pk.hex])
        stored = cursor.fetchone()[0]
    assert "JANE" not in stored
    assert crypto.decrypt(stored) == row.raw_description


def test_no_identifier_is_stored_anywhere(batch):
    for row in batch.rows.all():
        for text in (row.raw_description, row.merchant_name):
            assert "123456789" not in text
            assert "5000111122223333" not in text


def test_rules_suggest_categories(alice, chequing, bmo_bank_csv):
    dining = category(alice, "Dining")
    transactions.learn_rule(Actor.for_user(alice), alice, "Pizza Nova", dining)
    batch = services.create_batch(Actor.for_user(alice), chequing, bmo_bank_csv)
    rows = rows_by_merchant(batch)
    assert rows["PIZZA NOVA"].category == dining
    assert rows["LOBLAWS 1234 TORONTO ON"].category is None


def test_rules_for_archived_categories_dont_suggest(alice, chequing, bmo_bank_csv):
    dining = category(alice, "Dining")
    transactions.learn_rule(Actor.for_user(alice), alice, "Pizza Nova", dining)
    transactions.set_category_archived(Actor.for_user(alice), dining, True)
    batch = services.create_batch(Actor.for_user(alice), chequing, bmo_bank_csv)
    assert rows_by_merchant(batch)["PIZZA NOVA"].category is None


def test_create_batch_is_audited_once(alice, batch):
    events = AuditEvent.objects.filter(user=alice, object_type__startswith="imports.")
    assert [(e.action, e.object_type) for e in events] == [("create", "imports.importbatch")]


def test_unrecognised_file_saves_nothing(alice, chequing):
    with pytest.raises(ValidationError):
        services.create_batch(Actor.for_user(alice), chequing, b"Date,Amount\n2026-10-01,1\n")
    assert not ImportBatch.objects.exists()


def test_files_over_4mb_are_refused(alice, chequing, monkeypatch):
    monkeypatch.setattr(services, "MAX_FILE_BYTES", 10)
    with pytest.raises(ValidationError, match="4 MB"):
        services.create_batch(Actor.for_user(alice), chequing, b"x" * 11)


def test_cannot_import_into_another_users_account(bob, chequing, bmo_bank_csv):
    with pytest.raises(PermissionDenied):
        services.create_batch(Actor.for_user(bob), chequing, bmo_bank_csv)


def test_same_file_is_flagged_in_any_account(alice, batch, mastercard, bmo_bank_csv):
    again = services.create_batch(Actor.for_user(alice), mastercard, bmo_bank_csv)
    assert list(again.earlier_imports_of_same_file()) == [batch]
    services.discard_batch(Actor.for_user(alice), batch)
    assert not again.earlier_imports_of_same_file().exists()


# --- confirm_batch ---


def test_confirm_creates_imported_transactions(alice, chequing, batch):
    services.confirm_batch(Actor.for_user(alice), batch)
    batch.refresh_from_db()
    assert batch.status == BatchStatus.COMMITTED
    assert batch.committed_count == 6
    assert batch.committed_at is not None
    imported = Transaction.objects.filter(import_batch=batch)
    assert imported.count() == 6
    pizza = imported.get(merchant_name="PIZZA NOVA")
    assert pizza.source == "import"
    assert pizza.account == chequing
    assert pizza.currency == chequing.currency
    assert pizza.amount == Decimal("-45.67")
    assert pizza.kind == "expense"
    assert pizza.raw_description == "[DN]PIZZA NOVA #123"
    assert pizza.description_hash == transactions.description_hash("[DN]PIZZA NOVA #123")
    assert imported.get(merchant_name="PAYROLL DEPOSIT ACME CORP").kind == "income"


def test_confirm_purges_the_rows(alice, batch):
    services.confirm_batch(Actor.for_user(alice), batch)
    assert not ImportRow.objects.filter(batch=batch).exists()


def test_confirm_skips_excluded_rows(alice, batch):
    loblaws = rows_by_merchant(batch)["LOBLAWS 1234 TORONTO ON"]
    services.confirm_batch(Actor.for_user(alice), batch, excluded=[loblaws.pk])
    batch.refresh_from_db()
    assert batch.committed_count == 5
    assert not Transaction.objects.filter(merchant_name__startswith="LOBLAWS").exists()


def test_kept_suggestions_are_learned_and_picks_are_the_users(alice, chequing, bmo_bank_csv):
    actor = Actor.for_user(alice)
    dining, groceries = category(alice, "Dining"), category(alice, "Groceries")
    transactions.learn_rule(actor, alice, "Pizza Nova", dining)
    batch = services.create_batch(actor, chequing, bmo_bank_csv)
    rows = rows_by_merchant(batch)
    loblaws = rows["LOBLAWS 1234 TORONTO ON"]
    services.confirm_batch(actor, batch, categories={loblaws.pk: groceries})

    pizza = Transaction.objects.get(merchant_name="PIZZA NOVA")
    assert (pizza.category, pizza.category_source) == (dining, "learned")
    shop = Transaction.objects.get(merchant_name="LOBLAWS 1234 TORONTO ON")
    assert (shop.category, shop.category_source) == (groceries, "user")
    assert MerchantRule.objects.get(
        user=alice, merchant_key="loblaws 1234 toronto on"
    ).category == (groceries)
    uncategorized = Transaction.objects.get(merchant_name="PAYROLL DEPOSIT ACME CORP")
    assert (uncategorized.category, uncategorized.category_source) == (None, "")


def test_clearing_a_suggestion_forgets_the_rule(alice, chequing, bmo_bank_csv):
    actor = Actor.for_user(alice)
    transactions.learn_rule(actor, alice, "Pizza Nova", category(alice, "Dining"))
    batch = services.create_batch(actor, chequing, bmo_bank_csv)
    pizza = rows_by_merchant(batch)["PIZZA NOVA"]
    services.confirm_batch(actor, batch, categories={pizza.pk: None})
    assert Transaction.objects.get(merchant_name="PIZZA NOVA").category is None
    assert not MerchantRule.objects.filter(user=alice, merchant_key="pizza nova").exists()


def test_confirm_twice_is_refused(alice, batch):
    services.confirm_batch(Actor.for_user(alice), batch)
    with pytest.raises(ValidationError, match="waiting for review"):
        services.confirm_batch(Actor.for_user(alice), batch)
    assert Transaction.objects.count() == 6


def test_confirm_audits_each_transaction_and_the_batch(alice, batch):
    services.confirm_batch(Actor.for_user(alice), batch)
    events = AuditEvent.objects.filter(user=alice)
    assert events.filter(object_type="transactions.transaction", action="create").count() == 6
    update = events.get(object_type="imports.importbatch", action="update")
    assert update.changes["status"] == {"old": "parsed", "new": "committed"}


def test_another_user_cannot_confirm(bob, batch):
    with pytest.raises(PermissionDenied):
        services.confirm_batch(Actor.for_user(bob), batch)
    assert not Transaction.objects.exists()


# --- discard_batch ---


def test_discard_deletes_rows_and_adds_nothing(alice, batch):
    services.discard_batch(Actor.for_user(alice), batch)
    batch.refresh_from_db()
    assert batch.status == BatchStatus.DISCARDED
    assert not batch.rows.exists()
    assert not Transaction.objects.exists()


def test_cannot_discard_a_committed_batch(alice, batch):
    services.confirm_batch(Actor.for_user(alice), batch)
    with pytest.raises(ValidationError):
        services.discard_batch(Actor.for_user(alice), batch)


# --- undo_batch ---


def test_undo_deletes_the_imports_transactions_only(alice, chequing, batch):
    actor = Actor.for_user(alice)
    manual = transactions.create_transaction(
        actor, account=chequing, date=date(2026, 10, 1), merchant_name="Cash", amount=Decimal("-5")
    )
    services.confirm_batch(actor, batch)
    services.undo_batch(actor, batch)
    batch.refresh_from_db()
    assert batch.status == BatchStatus.UNDONE
    assert batch.undone_at is not None
    assert list(Transaction.objects.all()) == [manual]
    deletes = AuditEvent.objects.filter(object_type="transactions.transaction", action="delete")
    assert deletes.count() == 6


def test_undo_unlinks_transfer_halves_outside_the_batch(alice, chequing, mastercard, batch):
    actor = Actor.for_user(alice)
    services.confirm_batch(actor, batch)
    sent = Transaction.objects.get(merchant_name="E-transfer (sent)")
    other = transactions.create_transaction(
        actor,
        account=mastercard,
        date=date(2026, 10, 2),
        merchant_name="Payment",
        amount=Decimal("1500.00"),
    )
    transactions.mark_transfer(actor, sent, pair=other)
    services.undo_batch(actor, batch)
    other.refresh_from_db()
    assert other.transfer_pair is None


def test_undo_keeps_rules_taught_on_review(alice, chequing, batch):
    actor = Actor.for_user(alice)
    loblaws = rows_by_merchant(batch)["LOBLAWS 1234 TORONTO ON"]
    services.confirm_batch(actor, batch, categories={loblaws.pk: category(alice, "Groceries")})
    services.undo_batch(actor, batch)
    assert MerchantRule.objects.filter(user=alice).count() == 1


def test_cannot_undo_twice_or_before_confirming(alice, batch):
    actor = Actor.for_user(alice)
    with pytest.raises(ValidationError, match="imported batch"):
        services.undo_batch(actor, batch)
    services.confirm_batch(actor, batch)
    services.undo_batch(actor, batch)
    with pytest.raises(ValidationError):
        services.undo_batch(actor, batch)


def test_another_user_cannot_undo(alice, bob, batch):
    services.confirm_batch(Actor.for_user(alice), batch)
    with pytest.raises(PermissionDenied):
        services.undo_batch(Actor.for_user(bob), batch)
    assert Transaction.objects.count() == 6


def test_imported_transactions_still_refuse_a_plain_delete(alice, batch):
    services.confirm_batch(Actor.for_user(alice), batch)
    with pytest.raises(ValidationError, match="undoing the import"):
        transactions.delete_transaction(Actor.for_user(alice), Transaction.objects.first())


# --- purge_stale_batches (daily cron) ---


def age(batch, days):
    ImportBatch.objects.filter(pk=batch.pk).update(created_at=timezone.now() - timedelta(days=days))


def test_purge_discards_pending_batches_older_than_a_week(alice, chequing, bmo_bank_csv):
    stale = services.create_batch(Actor.for_user(alice), chequing, bmo_bank_csv)
    age(stale, 8)
    purged = services.purge_stale_batches(Actor.system(), alice, timezone.now() - timedelta(days=7))
    assert purged == 1
    stale.refresh_from_db()
    assert stale.status == BatchStatus.DISCARDED
    assert not ImportRow.objects.filter(batch=stale).exists()
    event = AuditEvent.objects.filter(object_id=str(stale.pk), action="update").get()
    assert event.actor_type == AuditEvent.ActorType.SYSTEM
    assert event.changes["status"] == {"old": "parsed", "new": "discarded"}


def test_purge_leaves_recent_committed_and_other_users_batches(
    alice, bob, chequing, bmo_bank_csv, bmo_credit_card_csv
):
    recent = services.create_batch(Actor.for_user(alice), chequing, bmo_bank_csv)
    age(recent, 6)
    committed = services.create_batch(Actor.for_user(alice), chequing, bmo_credit_card_csv)
    services.confirm_batch(Actor.for_user(alice), committed)
    age(committed, 30)
    bobs_account = banking.create_account(Actor.for_user(bob), name="Bob's", type="chequing")
    bobs = services.create_batch(Actor.for_user(bob), bobs_account, bmo_bank_csv)
    age(bobs, 30)

    purged = services.purge_stale_batches(Actor.system(), alice, timezone.now() - timedelta(days=7))
    assert purged == 0
    for batch, status in [
        (recent, BatchStatus.PARSED),
        (committed, BatchStatus.COMMITTED),
        (bobs, BatchStatus.PARSED),
    ]:
        batch.refresh_from_db()
        assert batch.status == status
    assert recent.rows.count() == 6
    assert bobs.rows.count() == 6


def test_purge_job_runs_from_the_daily_cron(alice, bob, chequing, bmo_bank_csv):
    stale = services.create_batch(Actor.for_user(alice), chequing, bmo_bank_csv)
    age(stale, 8)
    result = cron.run_daily(TimeBudget(60))
    assert result.failures == []
    stale.refresh_from_db()
    assert stale.status == BatchStatus.DISCARDED
    assert not ImportRow.objects.filter(batch=stale).exists()
