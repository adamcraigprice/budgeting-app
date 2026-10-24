"""Plaid vs statement duplicates: one money movement read once from a statement and once from
Plaid, in the same account. Plaid's date is usually the posting date and its merchant name is
Plaid's own, so rows match on the same amount, dates up to DUPLICATE_DAYS apart and similar
merchants. Nothing here saves; callers merge or flag what `matches` pairs."""

import re
from difflib import SequenceMatcher

from .models import merchant_key

DUPLICATE_DAYS = 3
# difflib's ratio between two merchant keys that counts as the same merchant.
SIMILAR_RATIO = 0.6
# Words that say what kind of movement it is, not who it was with.
GENERIC_WORDS = {
    "bill",
    "credit",
    "debit",
    "deposit",
    "fee",
    "interac",
    "online",
    "payment",
    "purchase",
    "received",
    "sent",
    "store",
    "transfer",
    "withdrawal",
}
SAME_TEXT, SIMILAR = 2, 1


def words(name):
    """The merchant's distinctive words: 4+ letters, not digits, not GENERIC_WORDS."""
    return {
        word
        for word in re.findall(r"[^\W_]+", merchant_key(name))
        if len(word) >= 4 and not word.isdigit() and word not in GENERIC_WORDS
    }


def similarity(a, b):
    """SAME_TEXT for the same bank text or merchant, SIMILAR for a shared distinctive word or
    close spelling ("Starbucks" and "Starbucks Coffee"), else 0. Takes transactions or import
    rows (date, merchant_name, description_hash)."""
    if a.description_hash and a.description_hash == b.description_hash:
        return SAME_TEXT
    key_a, key_b = merchant_key(a.merchant_name), merchant_key(b.merchant_name)
    if not key_a or not key_b:
        return 0
    if key_a == key_b:
        return SAME_TEXT
    if words(a.merchant_name) & words(b.merchant_name):
        return SIMILAR
    core_a, core_b = _core(a.merchant_name), _core(b.merchant_name)
    if core_a and core_b and SequenceMatcher(None, core_a, core_b).ratio() >= SIMILAR_RATIO:
        return SIMILAR
    return 0


def _core(name):
    """The merchant key without GENERIC_WORDS, for comparing spellings."""
    return " ".join(
        word for word in re.findall(r"[^\W_]+", merchant_key(name)) if word not in GENERIC_WORDS
    )


def matches(left, right, days=DUPLICATE_DAYS):
    """Pairs rows of `left` with rows of `right` (all from one account) that look like the same
    movement: the same amount, at most `days` apart, similar merchants. The best match is the
    most similar, then the closest date, and each side must be the other's best. When two
    candidates are equally good and differ, nothing matches (both rows stay); equally good
    candidates that are alike (two coffees on one day) are interchangeable, so they pair off.
    Each row is used once. Returns [(left_row, right_row)]."""
    free_left = sorted(left, key=lambda row: row.date)
    free_right = list(right)
    pairs = []
    for row in list(free_left):
        candidate = _best(row, free_right, days)
        if candidate is None:
            continue
        back = _best(candidate, free_left, days)
        if back is None or not _alike(back, row):
            continue
        free_left.remove(row)
        free_right.remove(candidate)
        pairs.append((row, candidate))
    return pairs


def _best(row, candidates, days):
    ranked = []
    for candidate in candidates:
        apart = abs((candidate.date - row.date).days)
        if candidate.amount != row.amount or apart > days:
            continue
        score = similarity(row, candidate)
        if score:
            ranked.append(((-score, apart), candidate))
    if not ranked:
        return None
    top = min(rank for rank, _ in ranked)
    best = [candidate for rank, candidate in ranked if rank == top]
    if all(_alike(best[0], other) for other in best[1:]):
        return best[0]
    return None


def _alike(a, b):
    return (
        a.date == b.date
        and merchant_key(a.merchant_name) == merchant_key(b.merchant_name)
        and a.description_hash == b.description_hash
    )
