"""Statement imports: parse an uploaded file into rows for review, then confirm, discard or undo.
Every function takes an Actor; transactions are written through apps.transactions.services."""

import hashlib
import json

from django.core.exceptions import ValidationError
from django.db import transaction as db_transaction
from django.db.models import Q
from django.utils import timezone

from apps.banking.models import (
    INVESTMENT_GROUPS,
    Account,
    BalanceSnapshot,
    HoldingSnapshot,
    HoldingSource,
    InvestmentTransaction,
)
from apps.core import services
from apps.transactions import services as transactions
from apps.transactions import transfers as own_transfers
from apps.transactions.aliases import AliasBook
from apps.transactions.labels import LabelBook
from apps.transactions.models import CategoryKind, CategorySource, RuleSource, Transaction
from apps.transactions.rules import Categorizer

from . import activity, balances, cleaning, intelligence, parsers
from .models import (
    BatchKind,
    BatchStatus,
    ColumnMapping,
    ImportBatch,
    ImportGroup,
    ImportRow,
    PendingInvestmentRow,
)
from .parsers.mapped import MappedLayout

# Vercel caps request bodies at 4.5 MB.
MAX_FILE_BYTES = 4 * 1024 * 1024


@db_transaction.atomic
def create_batch(
    actor, account, data, group=None, mapping=None, opened_account=False, copied=False
):
    """Parses the file's bytes (never written anywhere) and saves its rows for review, with
    identifiers stripped, categories suggested by the user's merchant rules or the built-in
    ones, and duplicates and likely transfers flagged (see `intelligence`). The batch joins
    `group` (files reviewed together), or a new group of its own. `opened_account` says the
    account was just opened for this file.

    The file is read by a built-in layout or one of the user's column mappings; an unknown one
    raises parsers.UnknownLayout. `mapping` (ColumnMapping field values, plus `names` for a file
    with no header row) reads it with a new mapping instead, saved for the next file like it.
    `copied` says the text was pasted: a saved mapping never reads it by itself, since the same
    columns come from pages that count money out either way (intake.inspect shows how it reads).

    A brokerage activity export (recognised by its header) is staged for the investment ledger
    instead (activity.stage): its rows keep their own currencies."""
    services.check_can_write(actor, account.user)
    if group is not None and group.user_id != account.user_id:
        raise ValidationError("Add files to your own imports only.")
    if len(data) > MAX_FILE_BYTES:
        raise ValidationError("Statement files can be at most 4 MB.")
    if mapping is None and not parsers.pdf.is_pdf(data) and not parsers.ofx.is_ofx(data):
        found = parsers.activity.parse(data, parsers.MAX_ROWS)
        if found is not None:
            if group is not None:
                group = _with_room(group, len(found.rows))
            return activity.stage(
                actor,
                account,
                found.layout.brokerage,
                found.layout.name,
                found.rows,
                hashlib.sha256(data).hexdigest(),
                group=group,
                skipped=found.skipped,
                opened_account=opened_account,
            )
    column_mapping = None
    if mapping is None:
        saved = () if copied else ColumnMapping.objects.for_user(account.user)
        result = parsers.parse(data, mappings=saved, debt=account.is_debt, copied=copied)
        if result.layout.name == parsers.mapped.NAME:
            column_mapping = ColumnMapping.objects.get(pk=result.layout.mapping_id)
    else:
        result, column_mapping = parse_with_new_mapping(
            actor, account.user, data, mapping, debt=account.is_debt, copied=copied
        )
    check_currency(result.rows, account)
    if group is None:
        group = services.create(actor, ImportGroup, user=account.user)
    else:
        group = _with_room(group, len(result.rows))
    dates = [row.date for row in result.rows]
    details = result.details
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
        bank_name=details.bank,
        last4=None if account.last4 or account.is_plaid else details.last4 or None,
        covers_to=details.covers_to and min(details.covers_to, timezone.localdate()),
        opened_account=opened_account,
        **closing_fields(account, details),
    )
    rows = []
    label_book = LabelBook(account.user)
    alias_book = AliasBook(account.user)
    for position, parsed in enumerate(result.rows):
        raw_description = cleaning.strip_identifiers(parsed.description)
        merchant = cleaning.clean_merchant(parsed.description, parsed.amount)
        rows.append(
            ImportRow(
                user=account.user,
                batch=batch,
                position=position,
                date=parsed.date,
                amount=parsed.amount,
                raw_description=raw_description,
                description_hash=transactions.description_hash(raw_description),
                merchant_name=alias_book.merchant(label_book.merchant(raw_description, merchant)),
            )
        )
    intelligence.suggest_categories(rows, Categorizer(account.user))
    intelligence.flag_duplicates(rows, batch)
    matched = intelligence.match_transfers(
        rows, batch, lambda: transactions.transfer_category(actor, account.user)
    )
    # Pending rows are short-lived and purged, so they aren't audited one by one; the batch is.
    ImportRow.objects.bulk_create(rows)
    ImportRow.objects.bulk_update(matched, [*intelligence.SUGGESTION_FIELDS, "transfer_match_row"])
    return batch


def remember_last4(actor, batch):
    """Saves the last 4 digits the file says on an account that has none, now that the user has
    confirmed they belong together, so the next file finds the account by itself. Returns the
    digits saved, or None."""
    account = Account.objects.get(pk=batch.account_id)
    if not batch.last4 or account.last4 or account.is_plaid:
        return None
    services.update(actor, account, last4=batch.last4)
    return batch.last4


def forget_last4(actor, batch):
    """Undo's half: takes back the digits this import saved, unless they've been changed since."""
    account = Account.objects.get(pk=batch.account_id)
    if batch.last4 and account.last4 == batch.last4:
        services.update(actor, account, last4="")


def closing_fields(account, details):
    """The batch's closing balance, when the file has one the account can use. A statement's
    balance on an investment account is its cash, not what it's worth, so that's left out."""
    if details.balance is None or details.balance_date is None:
        return {}
    if account.group in INVESTMENT_GROUPS:
        return {}
    # A file made tonight in another time zone can be dated tomorrow.
    day = min(details.balance_date, timezone.localdate())
    return {"closing_balance": details.balance, "closing_date": day}


def _with_room(group, count):
    """The group, locked, after checking it can take `count` more rows (both kinds count)."""
    group = ImportGroup.objects.select_for_update().get(pk=group.pk)
    batches = group.pending_batches()
    pending = (
        ImportRow.objects.filter(batch__in=batches).count()
        + PendingInvestmentRow.objects.filter(batch__in=batches).count()
    )
    if pending + count > parsers.MAX_ROWS:
        raise ValidationError(
            f"This review already has {pending:,} rows, and one review can hold at most "
            f"{parsers.MAX_ROWS:,}. Import it first, then upload this file on its own."
        )
    return group


def parse_with_new_mapping(actor, user, data, values, debt=False, copied=False):
    """Reads the file with the mapping in `values`, then saves it: over the user's mapping for
    the same header if there is one, else as a new one, unless one with no header row has these
    very answers already. Answers given to pasted text never change the ones files with that
    header are read with: they're used this once. Returns (ParseResult, ColumnMapping or None)."""
    preview = parsers.preview_of(data, copied)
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
    else:
        existing = ColumnMapping.objects.filter(user=user, **fields).first()
    unsaved = ColumnMapping(user=user, **fields)
    unsaved.names = preview.names if preview.has_header else names
    # The same header's saved mapping is updated below, so the unique constraint waits for that.
    unsaved.full_clean(validate_constraints=False)
    try:
        result = parsers.parse(
            data, layouts=[MappedLayout.from_mapping(unsaved)], debt=debt, copied=copied
        )
    except (parsers.UnknownLayout, parsers.NoRows):
        raise ValidationError(
            "No transactions could be read with these columns. Check the date column and its "
            "format, and the amount columns."
        ) from None
    fields["column_names"] = unsaved.column_names
    if existing is None:
        return result, services.create(actor, ColumnMapping, user=user, **fields)
    if copied and any(getattr(existing, name) != value for name, value in values.items()):
        return result, None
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
def confirm_group(actor, group, excluded=(), categories=None, renames=(), closing=None):
    """Confirms every batch in the group still waiting for review, all or nothing (see
    confirm_batch for `excluded`, `categories` and `renames`; `excluded` holds pending
    activity row IDs too), then links the transfers whose rows kept a transfer category and
    saves the closing balances the review kept: `closing` maps batch IDs to the amount, or None
    to count it from what was imported (balances.save). A file that's in another account and of
    which nothing was kept is discarded instead (left_elsewhere). Returns the confirmed batches."""
    services.check_can_write(actor, group.user)
    batches = list(group.pending_batches())
    if not batches:
        raise ValidationError("Nothing in this import is waiting for review.")
    closing = closing or {}
    left = [
        batch for batch in batches if batch.pk not in closing and left_elsewhere(batch, excluded)
    ]
    transfers = {}
    confirmed = [
        confirm_batch(actor, batch, excluded, categories, transfers, renames)
        for batch in batches
        if batch not in left
    ]
    link_transfers(actor, transfers)
    own_transfers.link_sure(actor, group.user)
    # Only now: deleting one file's rows clears the other files' matches with them.
    ImportRow.objects.filter(batch__in=confirmed).delete()
    for batch in left:
        _discard(actor, batch)
    # Oldest first, so a counted balance starts from one an earlier file states.
    keep = sorted((batch for batch in confirmed if batch.pk in closing), key=lambda b: b.last_date)
    saved = {batch.pk: balances.save(actor, batch, closing[batch.pk]) for batch in keep}
    return [saved.get(batch.pk) or balances.leave(actor, batch) for batch in confirmed]


def left_elsewhere(batch, excluded=()):
    """True for a file that's already in another account when every row was left out here: it
    isn't this account's file. Confirmed, it would still give the account the file's last 4
    digits, count as its latest statement (coverage.py) and pull the next file like it here."""
    if not batch.imported_elsewhere(batch.earlier_imports_of_same_file()):
        return False
    kept = batch.rows if batch.kind == BatchKind.TRANSACTIONS else batch.investment_rows
    return not kept.exclude(pk__in=excluded).exists()


@db_transaction.atomic
def confirm_batch(actor, batch, excluded=(), categories=None, transfers=None, renames=()):
    """Turns the batch's rows into transactions, except the `excluded` row IDs. `categories`
    maps row IDs to the category picked on the review (None for uncategorized); a pick that
    differs from the suggestion counts as the user's and teaches the merchant rule, and so does
    keeping a low-confidence suggestion. Picking the AI's suggested category (the review starts
    on it) accepts it: source ai, and it teaches the rule as an AI rule, never over the user's
    own. A row missing from `categories` keeps the rule's suggestion, never the AI's. `renames`
    is the row IDs whose AI merchant name the review kept ticked; a kept name becomes the row's
    merchant and an alias for later rows. The rows (and their raw text) are deleted afterwards.

    Rows matched as transfers that kept a transfer category are linked to their other half;
    confirm_group collects them in `transfers`, links them once every file is in and deletes
    the rows then."""
    batch = _locked(
        actor, batch, BatchStatus.PARSED, "Only a batch waiting for review can be confirmed."
    )
    if batch.kind == BatchKind.INVESTMENT_ACTIVITY:
        return activity.confirm(actor, batch, excluded)
    categories = categories or {}
    excluded = set(excluded)
    to_link = {} if transfers is None else transfers
    rule_book = transactions.RuleBook(actor, batch.user)
    label_book = LabelBook(batch.user)
    renames, renamed = set(renames), set()
    imported = []
    for row in batch.rows.select_related("category", "ai_category"):
        if row.pk in excluded:
            continue
        merchant = row.merchant_name
        if row.ai_merchant_name and row.pk in renames:
            if (merchant, row.ai_merchant_name) not in renamed:
                transactions.set_alias(actor, batch.user, merchant, row.ai_merchant_name)
                renamed.add((merchant, row.ai_merchant_name))
            merchant = row.ai_merchant_name
        category = categories.get(row.pk, row.category)
        is_transfer = category is not None and category.kind == CategoryKind.TRANSFER
        confidence = None
        if row.has_transfer_match and is_transfer:
            # Linking makes it the user's transfer, as marking one by hand does.
            source = CategorySource.USER
        elif category is not None and category != row.category and category == row.ai_category:
            source = CategorySource.AI
            rule_book.learn(merchant, category, RuleSource.AI)
        elif category != row.category:
            source = CategorySource.USER
            rule_book.learn(merchant, category)
        else:
            source, confidence = row.category_source or CategorySource.LEARNED, row.confidence
            if category is not None and row.is_low_confidence:
                rule_book.learn(merchant, category)
        transaction = transactions.imported_transaction(
            import_batch=batch,
            date=row.date,
            amount=row.amount,
            merchant_name=merchant,
            raw_description=row.raw_description,
            category=category,
            category_source=source,
            confidence=confidence,
            label_book=label_book,
        )
        imported.append(transaction)
        if row.has_transfer_match and is_transfer:
            to_link[row.pk] = (row, transaction)
    rule_book.save()
    transactions.create_imported_transactions(actor, batch.user, imported)
    if transfers is None:
        link_transfers(actor, to_link)
        batch.rows.all().delete()
    return services.update(
        actor,
        batch,
        status=BatchStatus.COMMITTED,
        committed_count=len(imported),
        committed_at=timezone.now(),
        last4=remember_last4(actor, batch),
    )


def link_transfers(actor, transfers):
    """Links each confirmed row's transaction (`transfers` maps row IDs to (row, transaction))
    with its matched other half: a saved transaction that's still unpaired and not settled as
    something else, or the transaction of the matched row if that row was confirmed as a
    transfer too. Returns how many pairs were linked."""
    linked = 0
    for row, transaction in transfers.values():
        transaction = Transaction.objects.get(pk=transaction.pk)
        if transaction.transfer_pair_id:
            continue  # linked from the other half already
        if row.transfer_match_row_id:
            other = transfers.get(row.transfer_match_row_id)
            pair = other and Transaction.objects.get(pk=other[1].pk)
        else:
            pair = (
                Transaction.objects.select_related("category")
                .filter(pk=row.transfer_match_id)
                .first()
            )
            if pair is not None and intelligence.is_settled(pair):
                pair = None
        if pair is None:
            continue
        try:
            transactions.mark_transfer(actor, transaction, pair)
        except ValidationError:
            continue  # the other half changed since the file was read
        linked += 1
    return linked


def account_to_close(batch):
    """The batch's account, when an upload opened it and it holds nothing besides this file:
    discarding or undoing the file then takes the account back too. None otherwise."""
    account = batch.account
    files = ImportBatch.objects.filter(account=account)
    if account.is_plaid or not files.filter(opened_account=True).exists():
        return None
    waiting_or_in = [BatchStatus.PARSED, BatchStatus.COMMITTED]
    if files.exclude(pk=batch.pk).filter(status__in=waiting_or_in).exists():
        return None
    # What undoing this file takes out of the account anyway.
    balance = balances.added(batch)
    its_own = {
        Transaction: Q(import_batch=batch),
        InvestmentTransaction: Q(import_batch=batch),
        HoldingSnapshot: Q(source=HoldingSource.DERIVED),
        BalanceSnapshot: Q(pk=balance.pk if balance else None),
    }
    for relation in Account._meta.related_objects:
        model = relation.related_model
        rows = model._base_manager.filter(**{relation.field.name: account})
        if model is ImportBatch:
            continue
        if model in its_own:
            rows = rows.exclude(its_own[model])
        if rows.exists():
            return None
    return account


def _close_account(actor, batch):
    """Deletes the account the upload opened, with its discarded and undone files, once nothing
    else is in it."""
    if account := account_to_close(batch):
        for each in ImportBatch.objects.filter(account=account):
            services.delete(actor, each)
        services.delete(actor, account)


@db_transaction.atomic
def discard_batch(actor, batch):
    """Deletes the batch's rows; an account opened for the file goes too if it's empty, and then
    the batch with it."""
    batch = _discard(actor, batch)
    _close_account(actor, batch)
    return batch


def _discard(actor, batch):
    batch = _locked(
        actor, batch, BatchStatus.PARSED, "Only a batch waiting for review can be discarded."
    )
    intelligence.release_transfer_matches(batch)
    batch.rows.all().delete()
    batch.investment_rows.all().delete()
    return services.update(actor, batch, status=BatchStatus.DISCARDED, last4=None)


@db_transaction.atomic
def undo_batch(actor, batch):
    """Deletes the transactions this import created, including any you've edited since (for a
    brokerage activity file, its investment transactions), the closing balance it added, the
    last 4 digits it saved on the account, and an account opened for it that's now empty."""
    batch = _locked(actor, batch, BatchStatus.COMMITTED, "Only an imported batch can be undone.")
    transactions.delete_imported_transactions(actor, batch)
    activity.delete_imported(actor, batch)
    forget_last4(actor, batch)
    batch = balances.take_back(actor, batch)
    batch = services.update(
        actor, batch, status=BatchStatus.UNDONE, undone_at=timezone.now(), last4=None
    )
    _close_account(actor, batch)
    return batch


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
