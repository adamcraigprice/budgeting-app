"""Opaque references the chat's AI uses for a user's rows instead of their names or ids.

A read tool hands out each row it lists with a short reference ("inc-kqmzrtwp" for an income period,
"exp-…" a recurring expense, "goal-…" a savings goal, "fund-…" a sinking fund, "cat-…" a category,
"term-…" a co-op or school term; "det-…" a detected recurring charge, by its merchant key,
`detected_ref`), and a propose tool that changes a row names it back by that reference. A reference
is a keyed hash of the owner and the row's id: it stays the same between chat turns, says nothing
about the row and can't be worked out from another one. `find` resolves it only among the user's own
rows of that type, so a reference from another user (or another type) matches nothing.

Letters only, so a reference never looks like a number to the redaction scanner."""

import hmac
from dataclasses import dataclass

from apps.budgets.models import FundKind, SinkingFund
from apps.core import crypto
from apps.planning.models import IncomePeriod, RecurringExpense, Term
from apps.transactions.models import Category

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


def ref(obj):
    """The row's reference for the AI, e.g. "goal-kqmzrtwp"."""
    return _made(_type_of(obj).prefix, f"{obj.user_id}:{obj.pk}")


def detected_ref(user, merchant_key):
    """A detected recurring charge's reference, e.g. "det-kqmzrtwp"."""
    return _made(DETECTED, f"{user.pk}:{merchant_key}")


def find_detected(user, value, candidates):
    """The candidate among `candidates` (the user's own, from planning.recurring.audit) whose
    reference is `value` (any case), or None."""
    value = (value or "").strip().lower()
    return next(
        (c for c in candidates if hmac.compare_digest(detected_ref(user, c.merchant_key), value)),
        None,
    )


def find(user, type_name, value, rows=None):
    """The user's own row of `type_name` whose reference is `value` (any case), or None.
    `rows` narrows the candidates further (a queryset of that type's rows)."""
    found = TYPES[type_name]
    value = (value or "").strip().lower()
    if not value.startswith(f"{found.prefix}-") or len(value) != len(found.prefix) + 1 + LENGTH:
        return None
    candidates = found.rows(user)
    if rows is not None:
        candidates = candidates.filter(pk__in=rows.values("pk"))
    return next((row for row in candidates if hmac.compare_digest(ref(row), value)), None)
