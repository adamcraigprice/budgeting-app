"""Statement imports: parse an uploaded file into rows for review, then confirm, discard or undo.
Every function takes an Actor; transactions are written through apps.transactions.services."""

import hashlib

from django.core.exceptions import ValidationError
from django.db import transaction as db_transaction
from django.utils import timezone

from apps.core import services
from apps.transactions import services as transactions
from apps.transactions.models import CategorySource, MerchantRule, merchant_key

from . import cleaning, parsers
from .models import BatchStatus, ImportBatch, ImportRow

# Vercel caps request bodies at 4.5 MB.
MAX_FILE_BYTES = 4 * 1024 * 1024


@db_transaction.atomic
def create_batch(actor, account, data):
    """Parses the file's bytes (never written anywhere) and saves its rows for review, with
    identifiers stripped and categories suggested by the user's merchant rules."""
    services.check_can_write(actor, account.user)
    if len(data) > MAX_FILE_BYTES:
        raise ValidationError("Statement files can be at most 4 MB.")
    result = parsers.parse(data)
    dates = [row.date for row in result.rows]
    batch = services.create(
        actor,
        ImportBatch,
        user=account.user,
        account=account,
        parser=result.layout.name,
        file_sha256=hashlib.sha256(data).hexdigest(),
        row_count=len(result.rows),
        skipped_count=result.skipped,
        first_date=min(dates),
        last_date=max(dates),
    )
    rules = {
        rule.merchant_key: rule.category
        for rule in MerchantRule.objects.filter(
            user=account.user, category__archived=False
        ).select_related("category")
    }
    rows = []
    for position, parsed in enumerate(result.rows):
        merchant = cleaning.clean_merchant(parsed.description, parsed.amount)
        rows.append(
            ImportRow(
                user=account.user,
                batch=batch,
                position=position,
                date=parsed.date,
                amount=parsed.amount,
                raw_description=cleaning.strip_identifiers(parsed.description),
                merchant_name=merchant,
                category=rules.get(merchant_key(merchant)),
            )
        )
    # Pending rows are short-lived and purged, so they aren't audited one by one; the batch is.
    ImportRow.objects.bulk_create(rows)
    return batch


@db_transaction.atomic
def confirm_batch(actor, batch, excluded=(), categories=None):
    """Turns the batch's rows into transactions, except the `excluded` row IDs. `categories`
    maps row IDs to the category picked on the review (None for uncategorized); a pick that
    differs from the suggestion counts as the user's and teaches the merchant rule. The rows
    (and their raw text) are deleted afterwards."""
    batch = _locked(
        actor, batch, BatchStatus.PARSED, "Only a batch waiting for review can be confirmed."
    )
    categories = categories or {}
    excluded = set(excluded)
    created = 0
    for row in batch.rows.select_related("category"):
        if row.pk in excluded:
            continue
        category = categories.get(row.pk, row.category)
        if category != row.category:
            source = CategorySource.USER
            transactions.learn_rule(actor, batch.user, row.merchant_name, category)
        else:
            source = CategorySource.LEARNED
        transactions.create_imported_transaction(
            actor,
            import_batch=batch,
            date=row.date,
            amount=row.amount,
            merchant_name=row.merchant_name,
            raw_description=row.raw_description,
            category=category,
            category_source=source,
        )
        created += 1
    batch.rows.all().delete()
    return services.update(
        actor,
        batch,
        status=BatchStatus.COMMITTED,
        committed_count=created,
        committed_at=timezone.now(),
    )


@db_transaction.atomic
def discard_batch(actor, batch):
    batch = _locked(
        actor, batch, BatchStatus.PARSED, "Only a batch waiting for review can be discarded."
    )
    batch.rows.all().delete()
    return services.update(actor, batch, status=BatchStatus.DISCARDED)


@db_transaction.atomic
def undo_batch(actor, batch):
    """Deletes the transactions this import created, including any you've edited since."""
    batch = _locked(actor, batch, BatchStatus.COMMITTED, "Only an imported batch can be undone.")
    for transaction in batch.transactions.all():
        transactions.delete_imported_transaction(actor, transaction)
    return services.update(actor, batch, status=BatchStatus.UNDONE, undone_at=timezone.now())


def purge_stale_batches(actor, user, older_than):
    """Discards the user's batches still waiting for review that were uploaded before
    `older_than`, deleting their rows and raw text (the daily cron calls this). Returns how many."""
    stale = ImportBatch.objects.filter(
        user=user, status=BatchStatus.PARSED, created_at__lt=older_than
    )
    count = 0
    for batch in stale:
        discard_batch(actor, batch)
        count += 1
    return count


def _locked(actor, batch, status, message):
    """The stored batch, locked, after checking who's writing and that it's in `status`, so a
    double-submitted confirm can't import twice."""
    stored = (
        ImportBatch.objects.select_for_update().select_related("account", "user").get(pk=batch.pk)
    )
    services.check_can_write(actor, stored.user)
    if stored.status != status:
        raise ValidationError(message)
    return stored
