"""Import intelligence, worked out when a file is read so the review can show it: a category
with a confidence per row, duplicates within the account, and likely transfers to or from the
user's other accounts. Nothing here saves; services.create_batch does."""

from collections import defaultdict
from datetime import timedelta

from apps.transactions import dedupe
from apps.transactions.models import (
    CategoryKind,
    CategorySource,
    Transaction,
    TransactionSource,
    merchant_key,
)
from apps.transactions.rules import LOW_CONFIDENCE, Categorizer

from .models import BatchStatus, ImportRow

# How far apart the two halves of a transfer can be (as with marking one by hand).
TRANSFER_DAYS = 5
SUGGESTION_FIELDS = ["category", "category_source", "confidence"]


def suggest_categories(rows, categorizer):
    for row in rows:
        suggestion = categorizer.suggest(row.merchant_name, row.amount)
        if suggestion is None:
            row.category, row.category_source, row.confidence = None, "", None
        else:
            row.category = suggestion.category
            row.category_source = suggestion.source
            row.confidence = suggestion.confidence


def flag_duplicates(rows, batch):
    """Points each row that repeats a transaction already in the batch's account, or a row of
    another file waiting for review into that account, at what it repeats: same date and
    amount, and the same bank text or merchant. Each one is matched once, so two real coffees
    on the same day are flagged only if the account already has two. Other accounts are never
    compared (a match there is a transfer, or a coincidence).

    Rows Plaid synced into the account are also matched the looser way Plaid needs
    (dedupe.matches: a few days apart, a similar merchant)."""
    if not rows:
        return
    window = (min(row.date for row in rows), max(row.date for row in rows))
    saved = Transaction.objects.filter(
        user=batch.user_id, account=batch.account_id, date__range=window
    ).order_by("date", "created_at")
    _claim(rows, saved, "duplicate_of", lambda each: each.merchant_key)
    _match_synced(rows, batch, window)
    pending = (
        ImportRow.objects.filter(
            user=batch.user_id,
            batch__account=batch.account_id,
            batch__status=BatchStatus.PARSED,
            date__range=window,
        )
        .exclude(batch=batch.pk)
        .order_by("batch__created_at", "position")
    )
    unflagged = [row for row in rows if not row.is_duplicate]
    _claim(unflagged, pending, "duplicate_of_row", lambda each: merchant_key(each.merchant_name))


def _match_synced(rows, batch, window):
    padding = timedelta(days=dedupe.DUPLICATE_DAYS)
    claimed = {row.duplicate_of_id for row in rows if row.duplicate_of_id}
    synced = (
        Transaction.objects.filter(
            user=batch.user_id,
            account=batch.account_id,
            source=TransactionSource.PLAID,
            date__range=(window[0] - padding, window[1] + padding),
        )
        .exclude(pk__in=claimed)
        .order_by("date", "created_at")
    )
    unflagged = [row for row in rows if not row.is_duplicate]
    for row, transaction in dedupe.matches(unflagged, list(synced)):
        row.duplicate_of = transaction


def _claim(rows, candidates, field, key_of):
    by_day_and_amount = defaultdict(list)
    for candidate in candidates:
        by_day_and_amount[(candidate.date, candidate.amount)].append(candidate)
    for row in rows:
        options = by_day_and_amount.get((row.date, row.amount), [])
        key = merchant_key(row.merchant_name)
        for index, candidate in enumerate(options):
            same_text = row.description_hash and candidate.description_hash == row.description_hash
            if same_text or key_of(candidate) == key:
                setattr(row, field, options.pop(index))
                break


def is_settled(item):
    """True when the user has said what this row or transaction is, and it isn't a transfer:
    they picked the category, or it came from a rule they taught for this exact merchant. Those
    are never proposed as one half of a transfer."""
    category = item.category
    if category is None or category.kind == CategoryKind.TRANSFER:
        return False
    if item.category_source == CategorySource.USER:
        return True
    return item.category_source == CategorySource.LEARNED and (
        item.confidence is None or item.confidence >= LOW_CONFIDENCE
    )


def match_transfers(rows, batch, transfer_category):
    """Finds the likely other half of each row's transfer: the opposite amount in the same
    currency, in another of the user's accounts, within TRANSFER_DAYS, among unpaired
    transactions and the rows of other files in the same review. The closest date wins; a tie
    proposes nothing, and each candidate is used once. A matched row is suggested the transfer
    category (from `transfer_category()`, called only when something matches).

    Returns earlier files' rows that were matched too, to save once `rows` exist."""
    eligible = [row for row in rows if row.amount and not row.is_duplicate and not is_settled(row)]
    if not eligible:
        return []
    account = batch.account
    window = (
        min(row.date for row in eligible) - timedelta(days=TRANSFER_DAYS),
        max(row.date for row in eligible) + timedelta(days=TRANSFER_DAYS),
    )
    proposed = set(
        ImportRow.objects.filter(
            user=batch.user_id, batch__status=BatchStatus.PARSED, transfer_match__isnull=False
        ).values_list("transfer_match", flat=True)
    )
    saved = [
        transaction
        for transaction in Transaction.objects.filter(
            user=batch.user_id,
            currency=account.currency,
            date__range=window,
            transfer_pair__isnull=True,
        )
        .exclude(account=account.pk)
        .select_related("category", "account")
        if transaction.pk not in proposed and not is_settled(transaction)
    ]
    others = [
        other
        for other in ImportRow.objects.filter(
            batch__group=batch.group_id,
            batch__status=BatchStatus.PARSED,
            batch__account__currency=account.currency,
            date__range=window,
            duplicate_of__isnull=True,
            duplicate_of_row__isnull=True,
            transfer_match__isnull=True,
            transfer_match_row__isnull=True,
        )
        .exclude(batch__account=account.pk)
        .select_related("category", "batch__account")
        if not is_settled(other)
    ]
    candidates = saved + others
    category = None
    updated = []
    for row in eligible:
        match = _closest(row, candidates)
        if match is None:
            continue
        candidates.remove(match)
        category = category or transfer_category()
        _suggest_transfer(row, category)
        if isinstance(match, Transaction):
            row.transfer_match = match
        else:
            row.transfer_match_row, match.transfer_match_row = match, row
            _suggest_transfer(match, category)
            updated.append(match)
    return updated


def _closest(row, candidates):
    distances = sorted(
        (abs((candidate.date - row.date).days), position)
        for position, candidate in enumerate(candidates)
        if candidate.amount == -row.amount
        and abs((candidate.date - row.date).days) <= TRANSFER_DAYS
    )
    if not distances or (len(distances) > 1 and distances[0][0] == distances[1][0]):
        return None
    return candidates[distances[0][1]]


def _suggest_transfer(row, category):
    row.category, row.category_source, row.confidence = category, CategorySource.RULE, None


def release_transfer_matches(batch):
    """Before the batch's rows go (discarded), rows of other files matched with them as
    transfers get their usual category suggestion back."""
    released = list(
        ImportRow.objects.filter(transfer_match_row__batch=batch.pk).exclude(batch=batch.pk)
    )
    if not released:
        return
    suggest_categories(released, Categorizer(batch.user))
    for row in released:
        row.transfer_match_row = None
    ImportRow.objects.bulk_update(released, [*SUGGESTION_FIELDS, "transfer_match_row"])
