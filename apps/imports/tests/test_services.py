import hashlib
import uuid
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import call, patch

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.test.utils import CaptureQueriesContext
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
        "Pizza Nova",
        "E-transfer (sent)",
        "Payroll Deposit Acme Corp",
        "Rogers",
        "E-transfer (received)",
        "Loblaws",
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
    assert rows["Pizza Nova"].category == dining
    assert rows["E-transfer (sent)"].category is None


def test_rules_for_archived_categories_dont_suggest(alice, chequing, bmo_bank_csv):
    dining = category(alice, "Dining")
    transactions.learn_rule(Actor.for_user(alice), alice, "Pizza Nova", dining)
    transactions.set_category_archived(Actor.for_user(alice), dining, True)
    batch = services.create_batch(Actor.for_user(alice), chequing, bmo_bank_csv)
    assert rows_by_merchant(batch)["Pizza Nova"].category is None


def test_create_batch_is_audited_once(alice, batch):
    events = AuditEvent.objects.filter(user=alice, object_type__startswith="imports.")
    assert sorted((e.action, e.object_type) for e in events) == [
        ("create", "imports.importbatch"),
        ("create", "imports.importgroup"),
    ]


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
    pizza = imported.get(merchant_name="Pizza Nova")
    assert pizza.source == "import"
    assert pizza.account == chequing
    assert pizza.currency == chequing.currency
    assert pizza.amount == Decimal("-45.67")
    assert pizza.kind == "expense"
    assert pizza.raw_description == "[DN]PIZZA NOVA #123"
    assert pizza.description_hash == transactions.description_hash("[DN]PIZZA NOVA #123")
    assert imported.get(merchant_name="Payroll Deposit Acme Corp").kind == "income"


def test_confirm_purges_the_rows(alice, batch):
    services.confirm_batch(Actor.for_user(alice), batch)
    assert not ImportRow.objects.filter(batch=batch).exists()


def test_confirm_skips_excluded_rows(alice, batch):
    loblaws = rows_by_merchant(batch)["Loblaws"]
    services.confirm_batch(Actor.for_user(alice), batch, excluded=[loblaws.pk])
    batch.refresh_from_db()
    assert batch.committed_count == 5
    assert not Transaction.objects.filter(merchant_name__startswith="LOBLAWS").exists()


def test_kept_suggestions_are_learned_and_picks_are_the_users(alice, chequing, bmo_bank_csv):
    actor = Actor.for_user(alice)
    dining, shopping = category(alice, "Dining"), category(alice, "Shopping")
    transactions.learn_rule(actor, alice, "Pizza Nova", dining)
    batch = services.create_batch(actor, chequing, bmo_bank_csv)
    rows = rows_by_merchant(batch)
    loblaws = rows["Loblaws"]
    services.confirm_batch(actor, batch, categories={loblaws.pk: shopping})

    pizza = Transaction.objects.get(merchant_name="Pizza Nova")
    assert (pizza.category, pizza.category_source, pizza.confidence) == (
        dining,
        "learned",
        Decimal("1.00"),
    )
    shop = Transaction.objects.get(merchant_name="Loblaws")
    assert (shop.category, shop.category_source, shop.confidence) == (shopping, "user", None)
    assert MerchantRule.objects.get(user=alice, merchant_key="loblaws").category == shopping
    uncategorized = Transaction.objects.get(merchant_name="E-transfer (sent)")
    assert (uncategorized.category, uncategorized.category_source) == (None, "")


def test_clearing_a_suggestion_forgets_the_rule(alice, chequing, bmo_bank_csv):
    actor = Actor.for_user(alice)
    transactions.learn_rule(actor, alice, "Pizza Nova", category(alice, "Dining"))
    batch = services.create_batch(actor, chequing, bmo_bank_csv)
    pizza = rows_by_merchant(batch)["Pizza Nova"]
    services.confirm_batch(actor, batch, categories={pizza.pk: None})
    assert Transaction.objects.get(merchant_name="Pizza Nova").category is None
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
    loblaws = rows_by_merchant(batch)["Loblaws"]
    services.confirm_batch(actor, batch, categories={loblaws.pk: category(alice, "Shopping")})
    services.undo_batch(actor, batch)
    rule = MerchantRule.objects.get(user=alice, merchant_key="loblaws")
    assert rule.category == category(alice, "Shopping")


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


def test_purge_job_runs_from_the_daily_cron(alice, bob, chequing, bmo_bank_csv, monkeypatch):
    monkeypatch.setattr(cron, "_GLOBAL_JOBS", {})  # the fx job would reach the Bank of Canada
    stale = services.create_batch(Actor.for_user(alice), chequing, bmo_bank_csv)
    age(stale, 8)
    result = cron.run_daily(TimeBudget(60))
    assert result.failures == []
    stale.refresh_from_db()
    assert stale.status == BatchStatus.DISCARDED
    assert not ImportRow.objects.filter(batch=stale).exists()


# --- groups: several files in one review ---


@pytest.fixture
def card_batch(alice, mastercard, batch, cibc_credit_card_csv):
    """A second file, uploaded into the same review as `batch`."""
    return services.create_batch(
        Actor.for_user(alice), mastercard, cibc_credit_card_csv, group=batch.group
    )


def test_each_upload_starts_its_own_group(alice, chequing, batch, cibc_bank_csv):
    other = services.create_batch(Actor.for_user(alice), chequing, cibc_bank_csv)
    assert other.group != batch.group
    assert other.group.user == alice


def test_a_file_can_join_an_earlier_upload(batch, card_batch):
    assert card_batch.group == batch.group
    assert list(batch.group.pending_batches().order_by("created_at")) == [batch, card_batch]


def test_joining_another_users_group_is_refused(alice, bob, batch, cibc_bank_csv):
    bobs = banking.create_account(Actor.for_user(bob), name="Bob's", type="chequing")
    with pytest.raises(ValidationError, match="your own imports"):
        services.create_batch(Actor.for_user(bob), bobs, cibc_bank_csv, group=batch.group)
    assert batch.group.batches.count() == 1


def test_one_review_holds_at_most_max_rows(
    alice, mastercard, batch, cibc_credit_card_csv, monkeypatch
):
    monkeypatch.setattr(services.parsers, "MAX_ROWS", 9)  # batch has 6 rows, the card file 4
    with pytest.raises(ValidationError, match="already has 6 rows"):
        services.create_batch(
            Actor.for_user(alice), mastercard, cibc_credit_card_csv, group=batch.group
        )
    # On its own it fits.
    assert services.create_batch(Actor.for_user(alice), mastercard, cibc_credit_card_csv)


def test_rows_already_confirmed_dont_count_toward_the_cap(
    alice, mastercard, batch, cibc_credit_card_csv, monkeypatch
):
    services.confirm_batch(Actor.for_user(alice), batch)
    monkeypatch.setattr(services.parsers, "MAX_ROWS", 4)
    services.create_batch(
        Actor.for_user(alice), mastercard, cibc_credit_card_csv, group=batch.group
    )


def test_confirm_group_imports_every_waiting_file(alice, batch, card_batch):
    row = card_batch.rows.first()
    confirmed = services.confirm_group(
        Actor.for_user(alice), batch.group, excluded=[row.pk], categories={}
    )
    assert {each.pk for each in confirmed} == {batch.pk, card_batch.pk}
    assert Transaction.objects.filter(import_batch=batch).count() == 6
    assert Transaction.objects.filter(import_batch=card_batch).count() == 3
    assert not ImportRow.objects.exists()


def test_confirm_group_skips_discarded_files(alice, batch, card_batch):
    services.discard_batch(Actor.for_user(alice), card_batch)
    services.confirm_group(Actor.for_user(alice), batch.group)
    card_batch.refresh_from_db()
    assert card_batch.status == BatchStatus.DISCARDED
    assert Transaction.objects.count() == 6


def test_confirm_group_with_nothing_waiting_is_refused(alice, batch):
    services.confirm_batch(Actor.for_user(alice), batch)
    with pytest.raises(ValidationError, match="Nothing in this import"):
        services.confirm_group(Actor.for_user(alice), batch.group)


def test_confirm_group_is_all_or_nothing(alice, batch, card_batch, monkeypatch):
    real = services.confirm_batch

    def fail_on_the_card(actor, each, *args):
        if each.pk == card_batch.pk:
            raise ValidationError("boom")
        return real(actor, each, *args)

    monkeypatch.setattr(services, "confirm_batch", fail_on_the_card)
    with pytest.raises(ValidationError):
        services.confirm_group(Actor.for_user(alice), batch.group)
    assert not Transaction.objects.exists()
    batch.refresh_from_db()
    assert batch.status == BatchStatus.PARSED


def test_another_user_cannot_confirm_a_group(bob, batch):
    with pytest.raises(PermissionDenied):
        services.confirm_group(Actor.for_user(bob), batch.group)
    assert not Transaction.objects.exists()


# --- currency and bank checks ---


def test_rows_in_another_currency_are_refused(alice, wealthsimple_investment_csv):
    usd = banking.create_account(
        Actor.for_user(alice), name="USD TFSA", type="tfsa", currency="USD"
    )
    with pytest.raises(ValidationError, match="has CAD rows, but USD TFSA is a USD account"):
        services.create_batch(Actor.for_user(alice), usd, wealthsimple_investment_csv)
    assert not ImportBatch.objects.exists()


def test_rows_in_the_accounts_currency_import(alice, wealthsimple_investment_csv):
    tfsa = banking.create_account(Actor.for_user(alice), name="TFSA", type="tfsa")
    batch = services.create_batch(Actor.for_user(alice), tfsa, wealthsimple_investment_csv)
    assert batch.row_count == 3
    assert batch.skipped_count == 2


@pytest.mark.parametrize(
    ("institution", "differs"),
    [("", False), ("CIBC", False), ("cibc bank", False), ("BMO", True)],
)
def test_bank_differs_from_account(alice, cibc_bank_csv, institution, differs):
    account = banking.create_account(
        Actor.for_user(alice), name="Chequing", type="chequing", institution_name=institution
    )
    batch = services.create_batch(Actor.for_user(alice), account, cibc_bank_csv)
    assert batch.bank == "CIBC"
    assert batch.bank_differs_from_account() is differs


# --- E-transfer labels ---


def label_jane(alice, chequing, text="Rent"):
    """Labels Jane Example from one of her e-transfers already saved."""
    from apps.transactions.tests.test_labels import synced

    row = synced(alice, chequing, "Interac e-Transfer to Jane Example", "-1500")
    return transactions.set_label(Actor.for_user(alice), row, text)[0]


def test_imported_e_transfers_take_the_persons_label_and_its_rule(alice, chequing, bmo_bank_csv):
    label_jane(alice, chequing)
    transactions.learn_rule(Actor.for_user(alice), alice, "Rent", category(alice, "Rent"))
    batch = services.create_batch(Actor.for_user(alice), chequing, bmo_bank_csv)
    rows = rows_by_merchant(batch)
    assert "Rent" in rows and "E-transfer (received)" in rows  # John has no label
    assert rows["Rent"].category == category(alice, "Rent")


def test_a_label_set_during_review_applies_on_confirm(alice, chequing, batch):
    label_jane(alice, chequing)
    services.confirm_group(Actor.for_user(alice), batch.group)
    imported = Transaction.objects.filter(import_batch=batch)
    assert imported.filter(merchant_name="Rent").count() == 1
    assert imported.get(merchant_name="Rent").counterparty_hash


def test_the_release_before_bank_name_can_still_save_a_batch(batch):
    """Its INSERT leaves the column out, during a deploy or after a rollback."""
    quote = connection.ops.quote_name
    columns = [field.column for field in ImportBatch._meta.local_fields]
    others = ", ".join(quote(name) for name in columns if name not in ("id", "bank_name"))
    table = quote(ImportBatch._meta.db_table)
    new_id = ImportBatch._meta.pk.get_db_prep_value(uuid.uuid4(), connection)
    with connection.cursor() as cursor:
        cursor.execute(
            f"INSERT INTO {table} (id, {others}) SELECT %s, {others} FROM {table}", [new_id]
        )
    assert ImportBatch.objects.exclude(pk=batch.pk).get().bank_name == ""


def big_file(rows):
    merchants = ["PIZZA NOVA", "KENSINGTON DELI", "TIM HORTONS #21", "ACME HARDWARE"]
    lines = ["First Bank Card,Transaction Type,Date Posted, Transaction Amount,Description"]
    for i in range(rows):
        day = f"2026{1 + i % 11:02}{1 + i % 28:02}"
        lines.append(f"'500000',DEBIT,{day},-{1 + i}.25,[PR]{merchants[i % 4]}")
    return "\r\n".join(lines).encode()


def test_a_long_file_takes_no_more_queries_than_a_short_one(alice, chequing):
    actor = Actor.for_user(alice)

    def queries(action, *args, **kwargs):
        with CaptureQueriesContext(connection) as captured:
            action(actor, *args, **kwargs)
        return len(captured)

    dining = category(alice, "Dining")
    counts = []
    for rows in (20, 400):
        batch = services.create_batch(actor, chequing, big_file(rows))
        picks = {row.pk: dining for row in batch.rows.all()}
        excluded = [row.pk for row in batch.rows.all() if not row.position]
        imported = queries(services.confirm_group, batch.group, excluded, picks)
        assert batch.transactions.count() == rows - 1
        ids = {str(pk) for pk in batch.transactions.values_list("pk", flat=True)}
        batch.refresh_from_db()
        undone = queries(services.undo_batch, batch)
        assert not batch.transactions.exists()
        # Every transaction still has its own events.
        events = AuditEvent.objects.filter(object_id__in=ids).values_list("action", "changes")
        actions = Counter(action for action, _ in events)
        assert actions == {"create": len(ids), "delete": len(ids)}
        assert all(changes["amount"] for action, changes in events if action == "create")
        counts.append((imported, undone))
    (short_import, short_undo), (long_import, long_undo) = counts
    assert long_import <= short_import + 10
    assert long_undo <= short_undo + 30


def test_importing_and_undoing_settle_earlier_budgets_again(alice, chequing):
    actor = Actor.for_user(alice)
    batch = services.create_batch(actor, chequing, big_file(40))
    with patch("apps.budgets.rollover.mark_changed") as marked:
        services.confirm_group(actor, batch.group)
    assert marked.call_args_list == [call(alice.pk, batch.first_date)]
    batch.refresh_from_db()
    with patch("apps.budgets.rollover.mark_changed") as marked:
        services.undo_batch(actor, batch)
    assert min(each.args[1] for each in marked.call_args_list) == batch.first_date
    assert marked.call_count < 40
