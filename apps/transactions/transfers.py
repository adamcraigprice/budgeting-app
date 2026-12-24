"""Money moved between the user's own accounts: an amount out of one account and the same amount
into another within a few days. Everything here is worked out in Python from the user's own
rows, with the AI on or off.

`possible(user)` finds the pairs still to be decided, for the user to mark or dismiss. Opposite
amounts alone also join a purchase to an unrelated refund, so a pair needs a sign that money was
moved (`_evidence`), and when two rows fit equally well neither is offered.
`link_sure` links without asking only what's already settled: both halves are transfers already,
or the user marked the same two sides before."""

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta
from itertools import product

from django.db import transaction as db_transaction
from django.utils import timezone

from apps.imports.cleaning import PERSON_TRANSFER_MERCHANTS, UNKNOWN_MERCHANT
from apps.imports.intelligence import TRANSFER_DAYS, is_settled

from . import services
from .models import CategorySource, Transaction, TransactionKind, TransferDismissal

# How far back pairs are looked for.
LOOKBACK_DAYS = 2 * 365

# What banks call money moved, as opposed to money spent or earned.
MOVED = re.compile(
    r"\b(?:e[\s-]?transfer|transfer|tfr|trf|virement|eft|electronic funds|deposit|withdrawal|"
    r"payment|online banking|internet banking|wire|funds|bmo|bank of montreal|cibc|rbc|"
    r"royal bank|td|scotiabank|tangerine|national bank|desjardins|simplii|eq bank|"
    r"wealthsimple|questrade|savings|chequing|tfsa|rrsp|fhsa|visa|mastercard|amex)\b",
    re.IGNORECASE,
)
# Money that came from or went to someone else, whatever else the text says.
NOT_MOVED = re.compile(
    r"\b(?:payroll|salary|wages?|interest|dividends?|refund|cash ?back|fees?|rebate|tax)\b",
    re.IGNORECASE,
)

# What `_look` says about one row.
MOVE, PLAIN, OTHER = "move", "plain", "other"


@dataclass(frozen=True)
class Pair:
    """`out` left one account and `into` reached another."""

    out: Transaction
    into: Transaction

    @property
    def key(self):
        return f"{self.out.pk}.{self.into.pk}"

    @property
    def ids(self):
        return self.out.pk, self.into.pk

    @property
    def amount(self):
        return self.into.amount

    @property
    def same_day(self):
        return self.out.date == self.into.date

    @property
    def already_transfers(self):
        return self.out.kind == self.into.kind == TransactionKind.TRANSFER

    @property
    def sides(self):
        """The two accounts and who each half names, or None when a half names no one: what
        the user teaches by marking this pair."""
        ends = [_end(self.out), _end(self.into)]
        return None if None in ends else tuple(ends)


def _end(row):
    """(account, who): the e-transfer's person by blind index, else the merchant. "E-transfer
    (sent)" with nobody's name could be anyone, so it's None."""
    if row.counterparty_hash:
        return row.account_id, row.counterparty_hash
    if not row.merchant_key or row.merchant_name in (*PERSON_TRANSFER_MERCHANTS, UNKNOWN_MERCHANT):
        return None
    return row.account_id, row.merchant_key


def _look(row):
    """MOVE when the row reads as money moved, OTHER when it's known to be something else (a
    category, or words like payroll), PLAIN when nothing says either."""
    if row.kind == TransactionKind.TRANSFER or row.counterparty_hash:
        return MOVE
    if NOT_MOVED.search(row.merchant_name):
        return OTHER
    if MOVED.search(row.merchant_name):
        return MOVE
    return PLAIN if row.category_id is None else OTHER


def _decided(row):
    """The user already said what this row is. A rule for "E-transfer (received)" doesn't
    count: it's about every e-transfer, not about who this one was with."""
    if row.category_source == CategorySource.LEARNED and (
        row.merchant_name in PERSON_TRANSFER_MERCHANTS
    ):
        return False
    return is_settled(row)


def _evidence(out, into):
    """How much says these opposite amounts are one transfer: 3 when both name the same person
    (the user), 2 when both read as moved money, 1 when one does or neither says anything but
    it's the same day. 0 isn't a pair."""
    looks = {_look(out), _look(into)}
    if OTHER in looks:
        return 0
    if out.counterparty_hash and out.counterparty_hash == into.counterparty_hash:
        return 3
    if looks == {MOVE}:
        return 2
    return 1 if MOVE in looks or out.date == into.date else 0


def _score(out, into):
    """How well two halves fit, best first: (evidence, days apart). None when they aren't a
    pair. Money that arrives on or after the day it left beats money that arrived before."""
    gap = (into.date - out.date).days
    evidence = _evidence(out, into)
    if out.account_id == into.account_id or abs(gap) > TRANSFER_DAYS or not evidence:
        return None
    return -evidence, gap * 2 if gap >= 0 else -gap * 2 + 1


def _unpaired(user, today):
    """The user's unpaired rows whose exact amount also went the other way, without the bank
    text (it's encrypted, and not needed)."""
    rows = Transaction.objects.for_user(user).filter(
        transfer_pair__isnull=True, date__gte=today - timedelta(days=LOOKBACK_DAYS)
    )
    seen = set(rows.order_by().values_list("amount", "currency").distinct())
    amounts = {amount for amount, currency in seen if amount and (-amount, currency) in seen}
    if not amounts:
        return []
    return [
        row
        for row in rows.filter(amount__in=amounts)
        .select_related("category", "account")
        .defer("raw_description", "notes")
        .order_by("date", "created_at", "pk")
        if not _decided(row)
    ]


def _tied(edges):
    """Edges that share a row, together, as (outs, ins) without repeats."""
    groups = []
    for out, into in edges:
        joined = [g for g in groups if out in g[0] or into in g[1]]
        groups = [g for g in groups if g not in joined]
        outs = [*(row for g in joined for row in g[0]), out]
        ins = [*(row for g in joined for row in g[1]), into]
        groups.append((list(dict.fromkeys(outs)), list(dict.fromkeys(ins))))
    return groups


def _one_day_one_account(rows):
    return len({(row.account_id, row.date) for row in rows}) == 1


def _matches(rows, dismissed):
    """Every pair among `rows`, best fit first, each row used once. When several fit equally
    well there's no telling which half is whose, so none is offered, except the same amount
    sent more than once in a day between the same two accounts: any way round is right."""
    by_amount = defaultdict(lambda: ([], []))
    for row in rows:
        by_amount[abs(row.amount), row.currency][row.amount > 0].append(row)
    found = []
    for outs, ins in by_amount.values():
        by_score = defaultdict(list)
        for out, into in product(outs, ins):
            score = _score(out, into)
            if score is not None and (out.pk, into.pk) not in dismissed:
                by_score[score].append((out, into))
        used = set()
        for score in sorted(by_score):
            edges = [e for e in by_score[score] if used.isdisjoint((e[0].pk, e[1].pk))]
            for left, right in _tied(edges):
                used.update(row.pk for row in (*left, *right))
                pairs = [Pair(out, into) for out, into in zip(left, right, strict=False)]
                clear = len(left) == len(right) == 1 or (
                    len(left) == len(right)
                    and _one_day_one_account(left)
                    and _one_day_one_account(right)
                    and dismissed.isdisjoint(pair.ids for pair in pairs)
                )
                if clear:
                    found += pairs
    return sorted(found, key=lambda pair: (pair.into.date, str(pair.out.pk)), reverse=True)


def dismissed_pairs(user):
    """{(money out id, money in id)} the user said aren't one transfer."""
    return set(TransferDismissal.objects.for_user(user).values_list("money_out", "money_in"))


def _found(user, today=None):
    return _matches(_unpaired(user, today or timezone.localdate()), dismissed_pairs(user))


def possible(user, today=None):
    """The pairs waiting for the user to say whether they're transfers, newest first. Two halves
    that are both transfers already change nothing, so they aren't asked about."""
    return [pair for pair in _found(user, today) if not pair.already_transfers]


def likely_half(transaction, candidates):
    """The one of `candidates` (`models.transfer_candidates`) to start from when the user marks
    `transaction` as a transfer: the nearest in days that isn't known to be something else.
    None when there's none, or when two are as near."""
    near = defaultdict(list)
    for each in candidates:
        if _look(each) != OTHER:
            near[abs((each.date - transaction.date).days)].append(each)
    closest = near[min(near)] if near else []
    return closest[0] if len(closest) == 1 else None


def undecided_ids(user):
    """The transactions in `possible`'s pairs: the AI isn't asked what they are."""
    return {pk for pair in possible(user) for pk in pair.ids}


@db_transaction.atomic
def mark(actor, pairs):
    """Marks each pair as a transfer (the user's say, as doing it by hand is) and returns how
    many were."""
    marked = 0
    for pair in pairs:
        services.mark_transfer(actor, pair.out, pair.into)
        marked += 1
    return marked


def _taught(user):
    """The `sides` of transfers the user marked themselves, less any they said no to since: a
    person who once sent them back what they'd sent isn't them."""
    marked = Transaction.objects.for_user(user).filter(
        amount__lt=0,
        transfer_pair__isnull=False,
        category_source=CategorySource.USER,
        transfer_pair__category_source=CategorySource.USER,
    )
    said_no = TransferDismissal.objects.for_user(user).select_related("money_out", "money_in")
    yes = {
        Pair(out, out.transfer_pair).sides
        for out in marked.select_related("transfer_pair").defer(
            "raw_description", "notes", "transfer_pair__raw_description", "transfer_pair__notes"
        )
    }
    return yes - {Pair(each.money_out, each.money_in).sides for each in said_no} - {None}


def link_sure(actor, user, today=None):
    """Links the pairs that need no question, after an import or a sync: both halves are
    transfers already, or the user marked the same two sides as a transfer before. They're
    linked by rule, so they don't count as the user's choice. Returns how many."""
    found = _found(user, today)
    if not found:
        return 0
    taught = _taught(user)
    linked = 0
    for pair in found:
        if pair.already_transfers or (pair.sides is not None and pair.sides in taught):
            services.mark_transfer(actor, pair.out, pair.into, source=CategorySource.RULE)
            linked += 1
    return linked
