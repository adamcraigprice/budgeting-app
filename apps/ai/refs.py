"""Opaque references the chat's AI uses for a user's rows instead of their names or ids.

A read tool hands out each row it lists with a short reference ("inc-kqmzrtwp" for an income period,
"exp-…" a recurring expense, "goal-…" a savings goal, "fund-…" a sinking fund, "cat-…" a category,
"term-…" a co-op or school term, "trip-…" a trip, "acct-…" a manual account, "txn-…" a
transaction, "bud-…" a category's budget; "det-…" a detected recurring charge, by its merchant
key, `detected_ref`), and a propose tool that changes a row names it back by that reference. A
reference is a keyed hash of the owner and the row's id: it stays the same between chat turns,
says nothing about the row and can't be worked out from another one. `find` (and `find_many`,
for several) resolves it only among the user's own rows of that type, so a reference from
another user (or another type) matches nothing.

Letters only, so a reference never looks like a number to the redaction scanner."""

import hmac
import re
from dataclasses import dataclass

from apps.banking.models import Account
from apps.banking.models import Source as AccountSource
from apps.budgets.models import Budget, FundKind, SinkingFund
from apps.core import crypto
from apps.planning.models import IncomePeriod, RecurringExpense, Term, Trip
from apps.transactions.models import Category, Transaction

ALPHABET = "abcdefghjkmnpqrstuvwxyz"
LENGTH = 8


@dataclass(frozen=True)
class RefType:
    """One kind of row the AI may name: its prefix, its model, the field values that tell it
    apart from the model's other rows (`kind`: a goal is a SinkingFund of kind goal) and those a
    row needs for a reference to find it (`active`: not archived)."""

    name: str
    prefix: str
    model: type
    kind: tuple = ()
    active: tuple = ()

    def rows(self, user):
        """The user's own rows a reference of this type may match."""
        return self.model.objects.for_user(user).filter(**dict(self.kind + self.active))

    def matches(self, obj):
        return isinstance(obj, self.model) and all(
            getattr(obj, field) == value for field, value in self.kind
        )


TYPES = {
    t.name: t
    for t in (
        RefType("goal", "goal", SinkingFund, (("kind", FundKind.GOAL),), (("archived", False),)),
        RefType("fund", "fund", SinkingFund, (("kind", FundKind.FUND),), (("archived", False),)),
        RefType("income", "inc", IncomePeriod),
        RefType("expense", "exp", RecurringExpense),
        RefType("category", "cat", Category, active=(("archived", False),)),
        RefType("term", "term", Term),
        RefType("trip", "trip", Trip),
        # Only manual accounts: a Plaid account's details come from the bank.
        RefType(
            "account",
            "acct",
            Account,
            (("source", AccountSource.MANUAL),),
            (("archived", False),),
        ),
        RefType("transaction", "txn", Transaction),
        RefType("budget", "bud", Budget),
    )
}


def _type_of(obj):
    found = next((t for t in TYPES.values() if t.matches(obj)), None)
    if found is None:
        raise ValueError(f"No reference type for {obj._meta.label}.")
    return found


# A detected recurring charge (planning.recurring.Candidate) isn't a row: its reference hashes
# the owner and its merchant key.
DETECTED = "det"


def _made(prefix, text):
    digest = bytes.fromhex(crypto.blind_index(text, f"ai.ref.{prefix}"))
    letters = "".join(ALPHABET[b % len(ALPHABET)] for b in digest[:LENGTH])
    return f"{prefix}-{letters}"


def _row_ref(prefix, user_id, pk):
    return _made(prefix, f"{user_id}:{pk}")


def type_name(obj):
    """The reference type's name for a row ("income", "goal", ...); ValueError when it has none."""
    return _type_of(obj).name


def ref(obj):
    """The row's reference for the AI, e.g. "goal-kqmzrtwp"."""
    return _row_ref(_type_of(obj).prefix, obj.user_id, obj.pk)


def detected_ref(user, merchant_key):
    """A detected recurring charge's reference, e.g. "det-kqmzrtwp"."""
    return _made(DETECTED, f"{user.pk}:{merchant_key}")


# Rows whose names stay out of the AI: it gets a stand-in (the reference in braces) to write in
# their place, and the app puts the name in when it shows the answer (`with_names`). By prefix:
# the model, the field with its name and what to call one that's gone.
NAMED = {
    "goal": (SinkingFund, "name", "a deleted goal"),
    "fund": (SinkingFund, "name", "a deleted fund"),
    "acct": (Account, "name", "a deleted account"),
    "term": (Term, "name", "a deleted term"),
    "exp": (RecurringExpense, "label", "a deleted expense"),
    "inc": (IncomePeriod, "label", "deleted pay"),
}
STAND_IN = re.compile(
    rf"`?(?P<open>\{{)?\b(?P<ref>(?:{'|'.join(NAMED)})-[{ALPHABET}]{{{LENGTH}}})\b(?(open)\}})`?"
)


def stand_in(obj):
    """What the AI writes for the row's name, e.g. "{goal-kqmzrtwp}". A linked account has one
    too, though no tool takes it (`TYPES`): it only shows the name."""
    prefix = "acct" if isinstance(obj, Account) else _type_of(obj).prefix
    return "{" + _row_ref(prefix, obj.user_id, obj.pk) + "}"


def with_names(user, text):
    """`text` from the AI as its reader sees it: each stand-in (or bare reference) as the name
    of the user's own row. A stand-in for a row that's gone says so."""
    wanted = {match["ref"] for match in STAND_IN.finditer(text)}
    if not wanted:
        return text
    names = {}
    for prefix in {ref.split("-")[0] for ref in wanted}:
        model, field, _gone = NAMED[prefix]
        for pk, name in model.objects.for_user(user).values_list("pk", field):
            names[_row_ref(prefix, user.pk, pk)] = name

    def shown(match):
        gone = NAMED[match["ref"].split("-")[0]][-1] if match["open"] else match.group()
        return names.get(match["ref"], gone)

    return STAND_IN.sub(shown, text)


def find_detected(user, value, candidates):
    """The candidate among `candidates` (the user's own, from planning.recurring.audit) whose
    reference is `value` (any case), or None."""
    value = (value or "").strip().lower()
    return next(
        (c for c in candidates if hmac.compare_digest(detected_ref(user, c.merchant_key), value)),
        None,
    )


def _wanted(found, value):
    value = (value or "").strip("{} ").lower()
    if not value.startswith(f"{found.prefix}-") or len(value) != len(found.prefix) + 1 + LENGTH:
        return None
    return value


def find_many(user, type_name, values, rows=None):
    """{value: row} for each of `values` (any case) that is the reference of one of the
    user's own rows of `type_name`; values that match nothing are left out. `rows` narrows
    the candidates further (a queryset of that type's rows). Hashes only the candidates' ids,
    so a user's thousands of transactions are cheap to search."""
    found = TYPES[type_name]
    wanted = {}
    for value in values:
        normal = _wanted(found, value)
        if normal is not None:
            wanted[normal] = value
    if not wanted:
        return {}
    candidates = found.rows(user)
    if rows is not None:
        candidates = candidates.filter(pk__in=rows.values("pk"))
    pks = {}
    for pk in candidates.values_list("pk", flat=True):
        made = _row_ref(found.prefix, user.pk, pk)
        if made in wanted:
            pks[pk] = wanted[made]
    by_pk = found.model.objects.in_bulk(list(pks))
    return {pks[pk]: row for pk, row in by_pk.items()}


def find(user, type_name, value, rows=None):
    """The user's own row of `type_name` whose reference is `value` (any case), or None.
    `rows` narrows the candidates further (a queryset of that type's rows)."""
    return next(iter(find_many(user, type_name, [value], rows).values()), None)
