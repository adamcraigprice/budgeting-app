"""Statement imports: parse an uploaded file into rows for review, then confirm, discard or undo.
Every function takes an Actor; transactions are written through apps.transactions.services."""

import hashlib
import json

from django.core.exceptions import ValidationError
from django.db import transaction as db_transaction
from django.utils import timezone

from apps.core import services
from apps.transactions import services as transactions
from apps.transactions.models import CategorySource, MerchantRule, merchant_key

from . import cleaning, parsers
from .models import BatchStatus, ColumnMapping, ImportBatch, ImportGroup, ImportRow
from .parsers.mapped import MappedLayout

# Vercel caps request bodies at 4.5 MB.
MAX_FILE_BYTES = 4 * 1024 * 1024


@db_transaction.atomic
def create_batch(actor, account, data, group=None, mapping=None):
    """Parses the file's bytes (never written anywhere) and saves its rows for review, with
    identifiers stripped and categories suggested by the user's merchant rules. The batch joins
    `group` (files reviewed together), or a new group of its own.

    The file is read by a built-in layout or one of the user's column mappings; an unknown one
    raises parsers.UnknownLayout. `mapping` (ColumnMapping field values, plus `names` for a file
    with no header row) reads it with a new mapping instead, saved for the next file like it."""
    services.check_can_write(actor, account.user)
    if group is not None and group.user_id != account.user_id:
        raise ValidationError("Add files to your own imports only.")
    if len(data) > MAX_FILE_BYTES:
        raise ValidationError("Statement files can be at most 4 MB.")
    column_mapping = None
    if mapping is None:
        result = parsers.parse(data, mappings=ColumnMapping.objects.for_user(account.user))
        if result.layout.name == parsers.mapped.NAME:
            column_mapping = ColumnMapping.objects.get(pk=result.layout.mapping_id)
    else:
        result, column_mapping = parse_with_new_mapping(actor, account.user, data, mapping)
    check_currency(result.rows, account)
    if group is None:
        group = services.create(actor, ImportGroup, user=account.user)
    else:
        group = ImportGroup.objects.select_for_update().get(pk=group.pk)
        pending = ImportRow.objects.filter(batch__in=group.pending_batches()).count()
        if pending + len(result.rows) > parsers.MAX_ROWS:
            raise ValidationError(
                f"This review already has {pending:,} rows, and one review can hold at most "
                f"{parsers.MAX_ROWS:,}. Import it first, then upload this file on its own."
            )
    dates = [row.date for row in result.rows]
    batch = services.create(
        actor,
        ImportBatch,
        user=account.user,
        group=group,
        account=account,
        parser=result.layout.name,
        mapping=column_mapping,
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


def parse_with_new_mapping(actor, user, data, values):
    """Reads the file with the mapping in `values`, then saves it: over the user's mapping for
    the same header if there is one, else as a new one. Returns (ParseResult, ColumnMapping)."""
    preview = parsers.preview_of(data)
    values = dict(values)
    names = values.pop("names", None)
    fields = {
        **values,
        "has_header": preview.has_header,
        "header_hash": preview.header_hash,
        "column_count": preview.column_count,
    }
    existing = None
    if preview.has_header:
        existing = ColumnMapping.objects.filter(
            user=user, has_header=True, header_hash=preview.header_hash
        ).first()
    unsaved = ColumnMapping(user=user, **fields)
    unsaved.names = preview.names if preview.has_header else names
    # The same header's saved mapping is updated below, so the unique constraint waits for that.
    unsaved.full_clean(validate_constraints=False)
    try:
        result = parsers.parse(data, layouts=[MappedLayout.from_mapping(unsaved)])
    except (parsers.UnknownLayout, parsers.NoRows):
        raise ValidationError(
            "No transactions could be read with these columns. Check the date column and its "
            "format, and the amount columns."
        ) from None
    fields["column_names"] = unsaved.column_names
    if existing is None:
        return result, services.create(actor, ColumnMapping, user=user, **fields)
    return result, services.update(actor, existing, **fields)


def update_mapping(actor, mapping, **fields):
    """Changes which column is which; `names` renames the columns of a file with no header row
    (a header row's names come from the file)."""
    names = fields.pop("names", None)
    if names is not None and not mapping.has_header:
        fields["column_names"] = json.dumps(list(names))
    return services.update(actor, mapping, **fields)


def delete_mapping(actor, mapping):
    """Forgets the mapping: the next file in its layout asks again. Imports made with it stay."""
    services.delete(actor, mapping)


def check_currency(rows, account):
    """Refuses a file whose rows say they're in another currency than the account."""
    others = sorted({row.currency for row in rows if row.currency} - {account.currency})
    if others:
        raise ValidationError(
            f"This file has {', '.join(others)} rows, but {account} is a {account.currency} "
            "account. Pick the matching account."
        )


@db_transaction.atomic
def confirm_group(actor, group, excluded=(), categories=None):
    """Confirms every batch in the group still waiting for review, all or nothing (see
    confirm_batch for `excluded` and `categories`). Returns the confirmed batches."""
    services.check_can_write(actor, group.user)
    batches = list(group.pending_batches())
    if not batches:
        raise ValidationError("Nothing in this import is waiting for review.")
    return [confirm_batch(actor, batch, excluded, categories) for batch in batches]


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
