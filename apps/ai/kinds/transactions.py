"""Proposal kinds for saved transactions: put rows found by find_transactions in a category
(optionally the same merchants' other rows too), and label the person on the other side of an
e-transfer. Rows are named by their "txn-" refs from find_transactions.

Only a row's category (and, for a labelled e-transfer, its merchant) ever changes: amounts and
dates stay as they are, which keeps Plaid-synced rows' amounts and dates off limits
(`kinds.NEVER_AVAILABLE`). The person's name in an e-transfer is never stored or sent: the label
matches them by a blind index, as on the transaction page."""

from dataclasses import dataclass, field

from django.core.exceptions import ValidationError
from django.db.models import Q

from apps.imports.cleaning import p2p_processor
from apps.transactions import labels
from apps.transactions import services as transaction_services
from apps.transactions.models import (
    CategorySource,
    MerchantLabel,
    MerchantRule,
    Transaction,
    merchant_key,
)

from .. import refs
from .base import Kind, ProposalError, any_category, cad, day_text, errors_text, typed_name

# Rows one recategorize proposal may name (find_transactions shows at most 50).
MAX_ROWS = 50
# Rows a preview lists one by one.
PREVIEW_ROWS = 10

TRANSACTION_REF = {
    "type": "string",
    "maxLength": 20,
    "description": 'A ref from find_transactions, e.g. "txn-abcdefgh".',
}


def _missing_rows():
    return ProposalError(
        "There's no transaction with that ref. Call find_transactions for the rows' refs, or "
        "ask the user which transactions they mean."
    )


def _merchant(row):
    """The merchant as find_transactions sends it: only the processor's name for a
    person-to-person processor's row, whose merchant text can carry a person's handle."""
    return p2p_processor(row.raw_description, row.merchant_name) or row.merchant_name


def _row_text(row):
    return f"{day_text(row.date)} · {_merchant(row)} · {cad(row.amount)} {row.currency}"


@dataclass
class Recategorize:
    """The change a set_transaction_category proposal describes (nothing unsaved to clean)."""

    user: object
    rows: list
    category: object
    include_similar: bool = False
    similar: list = field(default_factory=list)

    def full_clean(self):
        pass


def similar_rows(user, rows, category):
    """The same merchants' other rows that would take `category` too: not the named rows,
    not ones the user categorized themselves, not ones already in it."""
    keys = {row.merchant_key for row in rows if row.merchant_key}
    if not keys:
        return []
    return list(
        Transaction.objects.for_user(user)
        .filter(merchant_key__in=keys)
        .exclude(pk__in=[row.pk for row in rows])
        .exclude(category_source=CategorySource.USER)
        .exclude(Q(category=category))
    )


class SetTransactionCategory(Kind):
    name = "set_transaction_category"
    label = "Recategorize transactions"
    description = (
        "Propose putting transactions found by find_transactions (by their refs) in one of the "
        "user's categories, by name; with include_similar, the same merchants' other "
        'transactions too ("all my Uber Eats"). Later ones from those merchants follow. Only '
        "the category changes. It's only a proposal: the user confirms it in the app."
    )
    properties = {
        "refs": {"type": "array", "minItems": 1, "maxItems": MAX_ROWS, "items": TRANSACTION_REF},
        "category": {
            "type": "string",
            "minLength": 1,
            "maxLength": 60,
            "description": "One of the user's category names, exactly.",
        },
        "include_similar": {"type": "boolean"},
    }
    required = ("refs", "category")
    fields = {"transactions": "transactions", "category": "category", "include_similar": "bool"}
    writes = (Transaction, MerchantRule)

    def parse(self, user, arguments):
        wanted = list(dict.fromkeys(arguments["refs"]))
        found = refs.find_many(user, "transaction", wanted)
        if len(found) != len(wanted):
            raise _missing_rows()
        return {
            "transactions": [found[value] for value in wanted],
            "category": any_category(user, arguments["category"]),
            "include_similar": bool(arguments.get("include_similar")),
        }

    def build(self, user, values):
        rows = list(
            Transaction.objects.for_user(user)
            .filter(pk__in=[row.pk for row in values["transactions"]])
            .select_related("category")
            .order_by("-date", "-created_at")
        )
        if len(rows) != len(values["transactions"]):
            raise ProposalError("One of its transactions no longer exists.")
        category = values["category"]
        if category.archived:
            raise ProposalError(f"The category {category.name} is archived.")
        change = Recategorize(user, rows, category, bool(values.get("include_similar")))
        if change.include_similar:
            # The rows themselves are about to take the category, so a merchant's rows the
            # page's "Apply to others" would move are the ones not yet in it.
            change.similar = similar_rows(user, rows, category)
        if all(row.category_id == category.pk for row in rows) and not change.similar:
            raise ProposalError(f"Those transactions are already in {category.name}.")
        return change

    def check_draft(self, obj, earlier, today):
        pks = {row.pk for row in obj.rows}
        for draft in earlier:
            if isinstance(draft.obj, Recategorize) and pks & {row.pk for row in draft.obj.rows}:
                raise ProposalError(
                    "You already proposed a category for some of these transactions in this "
                    "answer. Propose each transaction's category once."
                )

    def _count(self, obj):
        rows = len(obj.rows)
        text = f"{rows} transaction{'s' * (rows != 1)}"
        if obj.similar:
            text += f" and {len(obj.similar)} more from the same merchants"
        return text

    def summary(self, obj):
        return f"Put {self._count(obj)} in {obj.category.name}"

    def preview(self, obj):
        rows = [["Category", obj.category.name], ["Transactions", self._count(obj)]]
        for row in obj.rows[:PREVIEW_ROWS]:
            was = row.category.name if row.category_id else "Uncategorized"
            rows.append([_row_text(row), f"now {was}"])
        if len(obj.rows) > PREVIEW_ROWS:
            rows.append(["And", f"{len(obj.rows) - PREVIEW_ROWS} more"])
        notes = [
            "Only the category changes: amounts, dates and merchants stay. Later transactions "
            f"from these merchants go to {obj.category.name} too."
        ]
        if obj.similar:
            notes.append(
                "The same merchants' other transactions move too, except ones you put in a "
                "category yourself."
            )
        return {"rows": rows, "months": [], "notes": notes}

    def apply(self, actor, user, values):
        change = self.check(user, values)
        written, by_merchant = [], {}
        for row in change.rows:
            fresh = Transaction.objects.get(pk=row.pk)
            transaction_services.recategorize(actor, fresh, change.category)
            written.append(("update", fresh))
            by_merchant.setdefault(fresh.merchant_key, fresh)
        if change.similar:
            # As the page's "Apply to others": the merchant's other rows take the category
            # as learned (not as the user's own pick).
            for row in by_merchant.values():
                transaction_services.apply_category_to_similar(actor, row)
            moved = Transaction.objects.filter(pk__in=[row.pk for row in change.similar])
            written += [("update", row) for row in moved]
        keys = {row.merchant_key for row in change.rows + change.similar if row.merchant_key}
        for rule in MerchantRule.objects.filter(user=user, merchant_key__in=keys):
            written.append(("update", rule))
        return written

    def form(self, user, obj, data=None):
        from ..forms import RecategorizeProposalForm

        return RecategorizeProposalForm(
            data,
            user=user,
            initial={"category": obj.category.pk, "include_similar": obj.include_similar},
        )


def label_text(value):
    """A label the user gave in chat: the app's own label rules and the scanner."""
    try:
        text = transaction_services.clean_label(value)
    except ValidationError as error:
        raise ProposalError(errors_text(error)) from None
    return typed_name(text, "label")


class SetMerchantLabel(Kind):
    name = "set_merchant_label"
    label = "Label an e-transfer person"
    description = (
        'Propose a label ("Rent", "Roommate") for the person on the other side of an '
        "e-transfer or person-to-person transfer, named by one of their transactions' refs "
        "from find_transactions (rows with person_transfer). Their transfers, past and "
        "future, then show the label as the merchant. Never a person's name. It's only a "
        "proposal: the user confirms it in the app."
    )
    properties = {
        "ref": TRANSACTION_REF,
        "label": {"type": "string", "minLength": 1, "maxLength": 100},
    }
    required = ("ref", "label")
    fields = {"transaction": "transaction", "label": "text"}
    writes = (MerchantLabel, Transaction, MerchantRule)

    def parse(self, user, arguments):
        row = refs.find(user, "transaction", arguments["ref"])
        if row is None:
            raise _missing_rows()
        if not labels.counterparty_hash(row.raw_description):
            raise ProposalError(
                "That transaction isn't a transfer to or from a person, so it can't be "
                "labelled. Only rows with person_transfer can."
            )
        return {"transaction": row, "label": label_text(arguments["label"])}

    def build(self, user, values):
        row = values["transaction"]
        chash = labels.counterparty_hash(row.raw_description)
        label = MerchantLabel.objects.filter(user=user, counterparty_hash=chash).first()
        if label is None:
            label = MerchantLabel(user=user, counterparty_hash=chash)
            label.current = None
        else:
            label.current = label.label
        label.label = values["label"]
        label.row = row
        return label

    def check_draft(self, obj, earlier, today):
        if any(
            isinstance(d.obj, MerchantLabel) and d.obj.counterparty_hash == obj.counterparty_hash
            for d in earlier
        ):
            raise ProposalError("You already proposed a label for this person in this answer.")

    def summary(self, obj):
        if obj.current:
            return f"Rename the e-transfer label “{obj.current}” to “{obj.label}”"
        return f"Label this e-transfer person “{obj.label}”"

    def preview(self, obj):
        named = Transaction.objects.for_user(obj.user).filter(
            Q(counterparty_hash=obj.counterparty_hash) | Q(pk=obj.row.pk)
        )
        old = {obj.current} if obj.current else set()
        shown = named.filter(
            merchant_key__in={merchant_key(name) for name in labels.PERSON_TRANSFER_MERCHANTS | old}
        ).count()
        rows = [
            ["Label", obj.label],
            ["Now", obj.current or _merchant(obj.row)],
            ["From", _row_text(obj.row)],
            ["Transactions it renames", str(max(shown, 1))],
        ]
        notes = [
            "Their transfers, sent and received, past and future, show this label as the "
            "merchant. Only a code for the person's name is stored, never the name."
        ]
        return {"rows": rows, "months": [], "notes": notes}

    def apply(self, actor, user, values):
        row = Transaction.objects.get(pk=values["transaction"].pk)
        existed = MerchantLabel.objects.filter(
            user=user, counterparty_hash=labels.counterparty_hash(row.raw_description)
        ).exists()
        label, _ = transaction_services.set_label(actor, row, values["label"])
        return [("update" if existed else "create", label)]

    def form(self, user, obj, data=None):
        from ..forms import LabelProposalForm

        return LabelProposalForm(data, user=user, initial={"label": obj.label})
