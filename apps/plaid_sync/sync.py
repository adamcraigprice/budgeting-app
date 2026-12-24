"""Plaid sync: balances, then /transactions/sync pages applied one at a time, then investments,
all within a time budget.

Each page is applied and its cursor saved in one transaction, so a sync cut short (time, an
outage) resumes from the last saved page on the next trigger. Rows are matched by Plaid's
transaction ID, so applying a page twice changes nothing. Synced rows get the same identifier
stripping, merchant cleanup and rules as imports before they're saved.
"""

import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F
from django.template.defaultfilters import pluralize
from django.utils import timezone

from apps.banking.models import Account
from apps.core import services
from apps.imports.cleaning import clean_merchant, clean_name, strip_identifiers
from apps.imports.intelligence import TRANSFER_DAYS, is_settled
from apps.transactions import dedupe, transfers
from apps.transactions import services as transaction_services
from apps.transactions.aliases import AliasBook
from apps.transactions.labels import LabelBook
from apps.transactions.models import (
    CategorySource,
    Transaction,
    TransactionKind,
    TransactionSource,
    transfer_candidates,
)
from apps.transactions.rules import Categorizer

from . import balances, categories, client, investments
from .models import INSTITUTION_CHECK_EVERY, UPDATE_FIELDS, ItemStatus, PlaidItem, Status

logger = logging.getLogger(__name__)

# Seconds each trigger may spend; well inside Vercel's 300.
SYNC_NOW_SECONDS = 120
STALE_SYNC_SECONDS = 60
STALE_AFTER = timedelta(hours=24)
# Items that sync's own success clears back to ok. A webhook's pending_expiration or revoked
# says something about consent that a working sync doesn't change.
RECOVERABLE = {ItemStatus.LOGIN_REQUIRED, ItemStatus.ERROR}
# How soon an item still waiting for its history is tried again by the stale sync.
RETRY_PENDING_AFTER = timedelta(minutes=10)

# Plaid hasn't sent the full history yet; the stale sync keeps asking.
HISTORY_NOT_READY = {"NOT_READY", "INITIAL_UPDATE_COMPLETE"}
MUTATION_DURING_PAGINATION = "TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION"
LOGIN_REQUIRED = "ITEM_LOGIN_REQUIRED"

UNREACHABLE = "Couldn't reach Plaid. What already synced is saved; try again shortly."
FAILED = "Plaid couldn't sync ({code}). What already synced is saved."
NEEDS_LOGIN = "Plaid needs you to log in to this bank again ({code})."
OUT_OF_TIME = "Still syncing; sync again to continue."
UNSAVABLE = "Plaid sent a transaction that couldn't be saved. Nothing from that page was saved."
UNEXPECTED = "Something in Plaid's answer couldn't be read. The next sync tries again."
CENT = Decimal("0.01")


@dataclass
class SyncResult:
    item: PlaidItem
    added: int = 0
    updated: int = 0
    removed: int = 0
    skipped: int = 0
    transfers: int = 0
    # New rows that turned out to be imported rows already there (merged into them).
    merged: int = 0
    # Accounts given today's balance, and investment accounts given today's holdings.
    balances: int = 0
    holdings: int = 0
    investments_added: int = 0
    # True once Plaid has nothing more to send for now.
    caught_up: bool = False
    error: str = ""

    def add(self, counts):
        for name in ("added", "updated", "removed", "skipped", "transfers", "merged"):
            setattr(self, name, getattr(self, name) + getattr(counts, name))

    @property
    def changed(self):
        """Something new to see. Balances and holdings are refreshed every time, so they
        don't count."""
        return bool(
            self.added or self.updated or self.removed or self.merged or self.investments_added
        )

    def summary(self):
        if self.error:
            return f"{self.item}: {self.error}"
        parts = [f"{self.added} new transaction{pluralize(self.added)}"]
        if self.updated:
            parts.append(f"{self.updated} updated")
        if self.removed:
            parts.append(f"{self.removed} removed")
        if self.merged:
            parts.append(f"{self.merged} matched to imported transaction{pluralize(self.merged)}")
        if self.transfers:
            parts.append(f"{self.transfers} transfer{pluralize(self.transfers)} linked")
        if self.investments_added:
            count = self.investments_added
            parts.append(f"{count} new investment transaction{pluralize(count)}")
        if self.balances:
            parts.append(f"balances for {self.balances} account{pluralize(self.balances)}")
        if self.holdings:
            parts.append(f"holdings for {self.holdings} account{pluralize(self.holdings)}")
        text = f"{self.item}: {', '.join(parts)}."
        if self.skipped:
            text += (
                f" Skipped {self.skipped} in accounts that aren't loaded or in another currency."
            )
        if not self.caught_up:
            text += f" {OUT_OF_TIME}"
        return text


def sync_item(actor, item, budget):
    """Records Plaid's balances (under its last update's date), applies transaction pages
    until Plaid has nothing more, then reads investments, stopping when the budget runs out or
    Plaid fails. Returns a SyncResult; Plaid's failures are in `error`, never raised."""
    services.check_can_write(actor, item.user)
    started = timezone.now()
    result = SyncResult(item)
    if not _sync_balances(actor, item, result):
        return result
    _sync_transactions(actor, item, budget, result)
    if result.caught_up and not result.error:
        _sync_investments(actor, item, budget, result)
    if result.caught_up and not result.error:
        _clear_request(actor, item, started)
    return result


def _clear_request(actor, item, started):
    """Clears a webhook's sync request this sync has answered. One that arrived after the sync
    started stays, since Plaid may have more than this sync read."""
    requested = (
        PlaidItem.objects.filter(pk=item.pk).values_list("sync_requested_at", flat=True).first()
    )
    if requested is not None and requested <= started:
        services.update(actor, item, sync_requested_at=None)


def _sync_balances(actor, item, result):
    """Balances from /accounts/get, the item's products and consent expiry, and when Plaid
    last updated it from the bank (/item/get), which dates those balances.
    Returns False when Plaid failed (the error is in `result`)."""
    try:
        info, accounts = client.get_accounts(item.credentials, item.access_token)
    except client.Unreachable:
        result.error = UNREACHABLE
        return False
    except client.PlaidError as error:
        result.error = _record_error(actor, item, error)
        return False
    fields = {"products": info.products, "consent_expires_at": info.consent_expires_at}
    update_status = _update_status_fields(item)
    fields.update(update_status)
    # Another item at the same bank may have saved Plaid's report on this one since it was
    # loaded (the cron loads every item first); saving this copy mustn't undo that. Without
    # /item/get's answer, the balances are dated by the stored update times, not this copy's.
    refresh = INSTITUTION_FIELDS if update_status else INSTITUTION_FIELDS + STATUS_FIELDS
    item.refresh_from_db(fields=refresh)
    with transaction.atomic():
        services.update(actor, item, **fields)
        result.balances = balances.record_balances(actor, item, accounts)
    if item.is_not_updating:
        _check_institution(actor, item)
    return True


def _update_status_fields(item):
    """When Plaid last updated the item from the bank, from /item/get, as PlaidItem fields.
    /accounts/get has already answered, so a failure here only leaves the last known times
    in place: it never fails the sync. Neither does a date we can't read (ValueError)."""
    try:
        status = client.get_update_status(item.credentials, item.access_token)
    except (client.Unreachable, client.PlaidError, ValueError):
        return {}
    return {
        "transactions_updated_at": status.transactions_succeeded_at,
        "transactions_update_failed_at": status.transactions_failed_at,
        "investments_updated_at": status.investments_succeeded_at,
        "investments_update_failed_at": status.investments_failed_at,
        "update_status_checked_at": timezone.now(),
    }


INSTITUTION_FIELDS = [
    "institution_checked_at",
    "institution_update_success",
    "institution_update_status",
    "institution_refresh_interval",
]
STATUS_FIELDS = [name for pair in UPDATE_FIELDS for name in pair] + ["update_status_checked_at"]


def _check_institution(actor, item):
    """For an item Plaid isn't updating: how Plaid's updates from its bank are going for
    everyone, from /institutions/get_by_id, at most once per INSTITUTION_CHECK_EVERY for the
    user's items at that bank, saved on all of them. Never fails the sync: when Plaid can't be
    reached the next sync tries again; when Plaid refuses, the attempt still counts."""
    if not item.institution_id:
        return
    same_bank = PlaidItem.objects.filter(user_id=item.user_id, institution_id=item.institution_id)
    now = timezone.now()
    if same_bank.filter(institution_checked_at__gt=now - INSTITUTION_CHECK_EVERY).exists():
        return
    try:
        status = client.get_institution_status(item.credentials, item.institution_id)
    except client.Unreachable:
        return
    except (client.PlaidError, ValueError):
        status = client.InstitutionStatus()
    fields = {
        "institution_checked_at": now,
        "institution_update_success": status.success,
        "institution_update_status": status.status,
        "institution_refresh_interval": status.refresh_interval,
    }
    with transaction.atomic():
        for other in same_bank.exclude(pk=item.pk):
            services.update(actor, other, **fields)
        services.update(actor, item, **fields)


def _sync_investments(actor, item, budget, result):
    try:
        counts = investments.sync_investments(actor, item, budget)
    except client.Unreachable:
        result.error = UNREACHABLE
        return
    except client.PlaidError as error:
        result.error = _record_error(actor, item, error)
        return
    result.holdings = counts.holdings
    result.investments_added = counts.added
    result.skipped += counts.skipped
    result.caught_up = counts.caught_up


def _sync_transactions(actor, item, budget, result):
    page_sync = _PageSync(actor, item)
    restarted = False
    while not budget.expired():
        try:
            page = client.sync_transactions(
                item.credentials, item.access_token, item.transactions_cursor
            )
        except client.Unreachable:
            result.error = UNREACHABLE
            break
        except client.PlaidError as error:
            if error.code == MUTATION_DURING_PAGINATION and not restarted:
                # Plaid wants the whole run again from where it started.
                restarted = True
                services.update(actor, item, transactions_cursor=item.pagination_cursor)
                continue
            result.error = _record_error(actor, item, error)
            break
        try:
            with transaction.atomic():
                counts = page_sync.apply(page)
                services.update(actor, item, **_cursor_fields(item, page))
        except ValidationError:
            # The whole page is rolled back, cursor included.
            result.error = UNSAVABLE
            break
        result.add(counts)
        if not page.has_more:
            result.caught_up = True
            break


def _cursor_fields(item, page):
    fields = {"transactions_cursor": page.next_cursor, "last_synced_at": timezone.now()}
    if not page.has_more:
        fields["pagination_cursor"] = page.next_cursor
        fields["sync_pending"] = page.update_status in HISTORY_NOT_READY
    if item.status in RECOVERABLE:
        fields["status"] = ItemStatus.OK
    return fields


def is_stale(item, now=None, after=STALE_AFTER):
    """Due for an automatic sync: a webhook asked for one, not synced for `after` (24 hours),
    or still waiting for Plaid's history and not tried in the last 10 minutes. Items that need a
    new login wait for the user."""
    if item.status == ItemStatus.LOGIN_REQUIRED:
        return False
    if item.last_synced_at is None or item.sync_requested_at is not None:
        return True
    age = (now or timezone.now()) - item.last_synced_at
    return age >= (RETRY_PENDING_AFTER if item.sync_pending else after)


def sync_stale(actor, user, budget, after=STALE_AFTER):
    """Syncs the user's stale items (connected keys only; `after` as in `is_stale`), the
    longest-waiting first, while time is left. Returns their SyncResults. An item whose data
    we can't take (Plaid sent something unexpected) doesn't stop the others."""
    services.check_can_write(actor, user)
    now = timezone.now()
    items = (
        PlaidItem.objects.for_user(user)
        .filter(credentials__status=Status.CONNECTED)
        .select_related("credentials")
        .order_by(F("last_synced_at").asc(nulls_first=True), "created_at")
    )
    results = []
    for item in items:
        if budget.expired():
            break
        if not is_stale(item, now, after):
            continue
        try:
            results.append(sync_item(actor, item, budget))
        except Exception as error:
            # The kind of error only: its text could carry account data.
            logger.error("Syncing Plaid item %s failed: %s", item.pk, type(error).__name__)
            results.append(SyncResult(item, error=UNEXPECTED))
    return results


def _record_error(actor, item, error):
    if error.code == LOGIN_REQUIRED:
        services.update(actor, item, status=ItemStatus.LOGIN_REQUIRED)
        return NEEDS_LOGIN.format(code=error.code)
    if error.error_type == "ITEM_ERROR":
        services.update(actor, item, status=ItemStatus.ERROR)
    return FAILED.format(code=error.code)


class _PageSync:
    """Applies pages for one item: added and modified rows, then merges new rows that repeat
    imported ones, then removed rows, then links the new rows' transfers."""

    def __init__(self, actor, item):
        self.actor = actor
        self.item = item
        self.categorizer = Categorizer(item.user)
        self.label_book = LabelBook(item.user)
        self.alias_book = AliasBook(item.user)

    def apply(self, page):
        """Applies the page and returns its counts (a SyncResult)."""
        self.result = SyncResult(self.item)
        self.accounts = {
            account.plaid_account_id: account
            for account in Account.objects.filter(user=self.item.user_id, plaid_item=self.item)
        }
        ids = {each.transaction_id for each in page.added + page.modified} | set(page.removed)
        ids |= {each.pending_transaction_id for each in page.added if each.pending_transaction_id}
        self.known = {
            row.plaid_transaction_id: row
            for row in Transaction.objects.filter(
                user=self.item.user_id,
                account__plaid_item=self.item,
                plaid_transaction_id__in=ids,
            ).select_related("category")
        }
        new_rows, transfer_like = [], set()
        for synced in page.added + page.modified:
            row = self._apply_one(synced)
            if row is not None:
                new_rows.append(row)
                if categories.looks_like_transfer(synced):
                    transfer_like.add(row.pk)
        new_rows = self._merge_duplicates(new_rows)
        for transaction_id in page.removed:
            row = self.known.pop(transaction_id, None)
            if row is not None:
                transaction_services.delete_imported_transaction(self.actor, row)
                self.result.removed += 1
        self._link_transfers(new_rows, transfer_like)
        return self.result

    def _apply_one(self, synced):
        """Creates or updates the row; returns it when it's new."""
        account = self.accounts.get(synced.account_id)
        if account is None or synced.currency != account.currency:
            self.result.skipped += 1
            return None
        raw = strip_identifiers(synced.description)
        amount = (-synced.amount).quantize(CENT)
        row = self.known.get(synced.transaction_id)
        if row is None and synced.pending_transaction_id:
            # A pending row posting: it keeps the user's category, merchant and notes.
            row = self.known.pop(synced.pending_transaction_id, None)
        if row is not None:
            transaction_services.update_synced_transaction(
                self.actor,
                row,
                plaid_transaction_id=synced.transaction_id,
                date=synced.date,
                amount=amount,
                pending=synced.pending,
                raw_description=raw,
            )
            self.known[synced.transaction_id] = row
            self.result.updated += 1
            return None
        merchant = self.alias_book.merchant(merchant_for(synced, raw, amount, self.label_book))
        suggestion = categories.suggest(self.categorizer, synced, merchant, amount, raw)
        row = transaction_services.create_synced_transaction(
            self.actor,
            account=account,
            plaid_transaction_id=synced.transaction_id,
            date=synced.date,
            amount=amount,
            pending=synced.pending,
            merchant_name=merchant,
            raw_description=raw,
            category=suggestion.category if suggestion else None,
            category_source=suggestion.source if suggestion else "",
            confidence=suggestion.confidence if suggestion else None,
        )
        self.known[synced.transaction_id] = row
        self.result.added += 1
        return row

    def _merge_duplicates(self, new_rows):
        """Merges each new row that repeats an imported row in its account (dedupe.matches:
        same amount, a few days apart, similar merchant, each the other's one best match) into
        that row, which keeps the user's merchant, category and notes and takes the Plaid ID.
        Every synced row in the window takes part in the matching, so an imported row an older
        synced row matches as well is left alone. Returns the new rows still standing."""
        by_account = defaultdict(list)
        for row in new_rows:
            by_account[row.account_id].append(row)
        merged = set()
        for account_id, rows in by_account.items():
            window = (
                min(row.date for row in rows) - timedelta(days=dedupe.DUPLICATE_DAYS),
                max(row.date for row in rows) + timedelta(days=dedupe.DUPLICATE_DAYS),
            )
            in_window = Transaction.objects.filter(
                user=self.item.user_id, account=account_id, date__range=window
            ).order_by("date", "created_at")
            synced = list(in_window.filter(source=TransactionSource.PLAID))
            imported = list(
                in_window.filter(source=TransactionSource.IMPORT, plaid_transaction_id="")
            )
            new_ids = {row.pk for row in rows}
            for synced_row, imported_row in dedupe.matches(synced, imported):
                if synced_row.pk not in new_ids:
                    continue
                kept = transaction_services.merge_duplicate(self.actor, synced_row, imported_row)
                self.known[kept.plaid_transaction_id] = kept
                merged.add(synced_row.pk)
                self.result.added -= 1
                self.result.merged += 1
        return [row for row in new_rows if row.pk not in merged]

    def _link_transfers(self, new_rows, transfer_like):
        """Links each new row to the other half of its transfer when one of the two looks like
        a transfer (Plaid says so, or it's in a transfer category): the opposite amount in
        another account within TRANSFER_DAYS, never a row the user settled in another
        category or two they said aren't a transfer. Each half must be the other's one closest
        match, so a tie on either side links nothing. Then the pairs the user has taught
        (`transfers.link_sure`)."""
        if not new_rows:
            return
        self.dismissed = {frozenset(ids) for ids in transfers.dismissed_pairs(self.item.user)}
        for row in new_rows:
            row.refresh_from_db()
            if row.transfer_pair_id or is_settled(row):
                continue
            pair = _closest(row, self._candidates(row, transfer_like))
            if pair is None or _closest(pair, self._candidates(pair, transfer_like)) != row:
                continue
            transaction_services.mark_transfer(self.actor, row, pair, source=CategorySource.RULE)
            self.result.transfers += 1
        self.result.transfers += transfers.link_sure(self.actor, self.item.user)

    def _candidates(self, row, transfer_like):
        def looks_like_transfer(each):
            return each.pk in transfer_like or each.kind == TransactionKind.TRANSFER

        return [
            candidate
            for candidate in transfer_candidates(row, TRANSFER_DAYS).select_related("category")
            if not is_settled(candidate)
            and frozenset((row.pk, candidate.pk)) not in self.dismissed
            and (looks_like_transfer(row) or looks_like_transfer(candidate))
        ]


def _closest(row, candidates):
    distances = sorted(
        (abs((candidate.date - row.date).days), position)
        for position, candidate in enumerate(candidates)
    )
    if not distances or (len(distances) > 1 and distances[0][0] == distances[1][0]):
        return None
    return candidates[distances[0][1]]


def merchant_for(synced, raw_description, amount, label_book=None):
    """Plaid's merchant name with identifiers, reference and phone numbers stripped, else the
    cleaned description. An e-transfer or a transfer between people never carries the
    counterparty's name: it gets the user's label for that person, or "E-transfer (sent)"."""
    if categories.is_person_transfer(raw_description):
        merchant = clean_merchant(raw_description, amount)
        return label_book.merchant(raw_description, merchant) if label_book else merchant
    return clean_name(synced.merchant_name) or clean_merchant(raw_description, amount)
