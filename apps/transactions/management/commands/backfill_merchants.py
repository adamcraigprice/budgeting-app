"""Brings saved transactions up to merchant cleanup v2.

For every imported or synced row: re-strips identifiers from the stored bank text (and its
blind index), sets the e-transfer counterparty hash labels match on, and rewrites the merchant
only while it still equals what the old cleanup (`imports.legacy_cleaning`) made from that
bank text, so a merchant the user edited (or Plaid named) stays. An e-transfer whose person has
a label takes the label. A learned merchant rule for an old name is copied to the new one, so
categories keep coming. Prints counts only, never names or descriptions. Idempotent: run it
again and nothing changes.

    manage.py backfill_merchants [--dry-run] [--email someone@example.com]
"""

from collections import Counter

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction as db_transaction

from apps.core import services
from apps.core.audit import Actor
from apps.imports import cleaning, legacy_cleaning
from apps.transactions import labels
from apps.transactions.models import (
    MerchantRule,
    RuleSource,
    Transaction,
    TransactionSource,
    merchant_key,
)
from apps.transactions.services import description_hash
from apps.users.models import User

CHUNK = 500
COUNTED = {
    "merchant_name": "merchant",
    "raw_description": "raw",
    "counterparty_hash": "counterparty",
}


class Command(BaseCommand):
    help = "Rewrites saved merchants with cleanup v2 and fills e-transfer counterparty hashes."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Count changes, save nothing.")
        parser.add_argument("--email", help="Only this user's transactions.")

    def handle(self, *args, dry_run=False, email=None, **options):
        users = User.objects.order_by("pk")
        if email:
            users = users.filter(email=email.strip().lower())
            if not users.exists():
                raise CommandError("No user has that email.")
        totals = Counter()
        for user in users:
            counts = backfill_user(user, dry_run=dry_run)
            totals.update(counts)
        verb = "Would change" if dry_run else "Changed"
        self.stdout.write(
            f"{verb}: {totals['merchant']} merchant(s), {totals['raw']} bank description(s), "
            f"{totals['counterparty']} counterparty hash(es), {totals['rule']} rule(s) copied; "
            f"{totals['seen']} transaction(s) checked."
        )


def backfill_user(user, dry_run=False):
    """Backfills one user's rows in one transaction. Returns a Counter of what changed."""
    counts = Counter()
    actor = Actor.system()
    book = labels.LabelBook(user)
    renamed = set()  # (old merchant_key, new merchant_key)
    with db_transaction.atomic():
        rows = Transaction.objects.filter(user=user).exclude(source=TransactionSource.MANUAL)
        for row in rows.order_by("pk").iterator(chunk_size=CHUNK):
            counts["seen"] += 1
            fields = changes_for(row, book)
            if not fields:
                continue
            for name, counter in COUNTED.items():
                counts[counter] += name in fields
            if "merchant_name" in fields:
                renamed.add((row.merchant_key, merchant_key(fields["merchant_name"])))
            if not dry_run:
                services.update(actor, row, **fields)
        counts["rule"] = copy_rules(actor, user, renamed, dry_run)
        if dry_run:
            db_transaction.set_rollback(True)
    return counts


def changes_for(row, book):
    """The fields cleanup v2 changes on this row (empty when it's up to date)."""
    raw = row.raw_description or ""
    if not raw:
        return {}
    fields = {}
    new_raw = cleaning.strip_identifiers(raw)
    if new_raw != raw:
        fields["raw_description"] = new_raw
        fields["description_hash"] = description_hash(new_raw)
    chash = labels.counterparty_hash(new_raw)
    if chash != row.counterparty_hash:
        fields["counterparty_hash"] = chash
    if row.merchant_name == legacy_cleaning.clean_merchant(raw, row.amount):
        merchant = book.merchant(new_raw, cleaning.clean_merchant(new_raw, row.amount))
        if merchant != row.merchant_name:
            fields["merchant_name"] = merchant
    elif labels.is_default_merchant(row.merchant_name):
        merchant = book.merchant(new_raw, row.merchant_name)
        if merchant != row.merchant_name:
            fields["merchant_name"] = merchant
    return fields


def copy_rules(actor, user, renamed, dry_run):
    """Gives each new merchant name the learned rule its old name had, unless it has one."""
    copied = 0
    existing = {rule.merchant_key: rule for rule in MerchantRule.objects.filter(user=user)}
    for old_key, new_key in sorted(renamed):
        rule = existing.get(old_key)
        if rule is None or new_key in existing or not new_key:
            continue
        copied += 1
        if not dry_run:
            existing[new_key] = services.create(
                actor,
                MerchantRule,
                user=user,
                merchant_key=new_key,
                category=rule.category,
                source=rule.source or RuleSource.LEARNED,
            )
        else:
            existing[new_key] = rule
    return copied
