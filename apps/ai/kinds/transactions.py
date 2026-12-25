"""Proposal kinds for transactions: add one the user tells the chat about (cash they spent), put
rows found by find_transactions in a category (optionally the same merchants' other rows too),
and label the person on the other side of an e-transfer. Rows are named by their "txn-" refs
from find_transactions.

A new transaction only goes into an account kept by hand: a linked account's come from its
bank, and one added here would be there twice after the next sync. On a saved row only the
category (and, for a labelled e-transfer, its merchant) ever changes: amounts and dates stay,
which keeps Plaid-synced rows' amounts and dates off limits (`kinds.NEVER_AVAILABLE`). The
person's name in an e-transfer is never stored or sent: the label matches them by a blind
index, as on the transaction page."""

from dataclasses import dataclass, field

from django.core.exceptions import ValidationError
from django.db.models import Q

from apps.banking import services as banking_services
from apps.banking.lookup import accounts_called, says
from apps.banking.models import INVESTMENT_GROUPS, Account, AccountType
from apps.banking.models import Source as AccountSource
from apps.core.money import Currency
from apps.imports.cleaning import p2p_processor
from apps.transactions import labels, transfers
from apps.transactions import services as transaction_services
from apps.transactions.models import (
    Category,
    CategoryKind,
    CategorySource,
    MerchantLabel,
    MerchantRule,
    Transaction,
    TransactionSource,
    TransferDismissal,
    merchant_key,
)

from .. import refs
from .banking import ACCOUNT_SAID, find_account
from .base import (
    DATE,
    LABEL,
    MONEY,
    Kind,
    ProposalError,
    any_category,
    cad,
    day_text,
    draft_day,
    errors_text,
    money_in,
    optional,
    parse_date,
    parse_money,
    typed_name,
)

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
    return f"{day_text(row.date)} · {_merchant(row)} · {money_in(row.amount, row.currency)}"


IF_CASH = (
    'If they paid or got cash, call this again now with "cash" as the account: one proposal adds '
    "it with a Cash account."
)


def usual_account(user):
    """The account a hand-added transaction goes in when the user didn't say: the one their
    last hand-added transaction is in, else the only one kept by hand."""
    accounts = Account.objects.for_user(user).filter(source=AccountSource.MANUAL, archived=False)
    choices = [a for a in accounts if a.group not in INVESTMENT_GROUPS]
    if not choices:
        raise ProposalError(
            "The user has no account kept by hand, and a linked account's transactions come from "
            f"the bank. {IF_CASH} Otherwise it isn't theirs to add: it comes with the bank's."
        )
    account = transaction_services.usual_account(user, choices)
    if account is None:
        raise ProposalError(
            f"The user has no one obvious account for it. {IF_CASH} Otherwise ask which it was "
            "paid from, by the name the app shows, then call this again with their words as the "
            "account."
        )
    return account


def account_paid_from(user, said):
    """The account the user named, or the usual one when they named none. "Cash" alone is how
    they paid, unless an account is called just that: it goes in the usual account, and None (a
    new Cash account, made with the transaction) when there isn't one or it's a card or a loan,
    which cash never comes out of."""
    said = (said or "").strip()
    if said and says(said, "cash"):
        accounts = Account.objects.for_user(user).filter(archived=False)
        if not any(says(said, account.name) for account in accounts):
            try:
                usual = usual_account(user)
            except ProposalError:
                return None
            return None if usual.is_debt else usual
    if not said:
        return usual_account(user)
    return find_account(user, said, among=lambda a: a.group not in INVESTMENT_GROUPS)


def cash_account(user):
    """The user's account called just "Cash", if they have one they can add to."""
    accounts = Account.objects.for_user(user).filter(source=AccountSource.MANUAL, archived=False)
    open_ones = (a for a in accounts if a.group not in INVESTMENT_GROUPS)
    return next((a for a in open_ones if says(a.name, "cash")), None)


def new_cash_account(user):
    return Account(
        user=user,
        source=AccountSource.MANUAL,
        name="Cash",
        type=AccountType.OTHER,
        currency=Currency.CAD,
    )


class AddTransaction(Kind):
    name = "add_transaction"
    label = "Add a transaction"
    description = (
        "Propose one purchase or payment the user says they made or got, like cash. Linked "
        "accounts' transactions come from the bank, so this is for accounts kept by hand. It's "
        "only a proposal: the user confirms it in the app."
    )
    properties = {
        "direction": {"type": "string", "enum": ["spent", "received"]},
        "amount": {**MONEY, "description": 'In the account\'s currency: "12.50".'},
        "merchant": {**LABEL, "description": "Where, or what for. Never a person's name."},
        "category": {
            "type": "string",
            "maxLength": 60,
            "description": "Optional. One of the user's category names, exactly.",
        },
        "date": {**DATE, "description": "Optional, default today."},
        "account": {
            **ACCOUNT_SAID,
            "description": "The account, in the user's own words, whenever they name one or its "
            'bank ("from my BMO chequing"), or "cash" for cash. Leave it out when they don\'t say. '
            "You aren't told accounts' names, so don't look for it: the app finds it.",
        },
    }
    required = ("direction", "amount", "merchant")
    fields = {
        "direction": "text",
        "amount": "money",
        "merchant": "text",
        "category": "category",
        "date": "date",
        "account": "manual_account",
        "cash": "bool",  # "cash" was all they said of the account
    }
    writes = (Transaction, MerchantRule, Account)
    key_rows = ("Category", "New account", "Paid in cash")

    corrected_same_day = True

    def likeness(self, args, earlier):
        """The same amount or the same place is the same purchase, corrected; its own date doesn't
        count, as one left out becomes today. A correction usually changes one of the two, and
        two purchases in a row usually differ in both."""
        place = merchant_key(args["merchant"]) == merchant_key(earlier["merchant"])
        amount = parse_money(args["amount"]) == parse_money(earlier["amount"])
        day = args["date"] == earlier["date"]
        if args["direction"] != earlier["direction"]:  # a refund, unless that's all that changed
            return int(place and amount and day)
        return 4 * place + 2 * amount + day if place or amount else 0

    def parse(self, user, arguments):
        account = account_paid_from(user, arguments.get("account"))
        category = arguments.get("category")
        return {
            "direction": arguments["direction"],
            "amount": parse_money(arguments["amount"]),
            "merchant": typed_name(arguments["merchant"], "transaction"),
            "category": any_category(user, category) if category else None,
            "date": optional(arguments, "date", parse_date, "date") or draft_day(),
            "account": account,
            "cash": says(arguments.get("account") or "", "cash"),
        }

    def check_values(self, values, today):
        if values["date"] > today:
            raise ProposalError(
                f"That day hasn't happened yet: today is {today.isoformat()}. For something "
                "still to come, propose a planned expense or income instead."
            )

    def build(self, user, values):
        # One proposed cash purchase may have added the Cash account another still waits for.
        account = values["account"] or cash_account(user) or new_cash_account(user)
        if account.group in INVESTMENT_GROUPS:
            raise ProposalError(
                "That's an investment account, and purchases aren't recorded in one. Use the "
                "everyday account it was paid from."
            )
        spent = values["direction"] == "spent"
        amount = -values["amount"] if spent else values["amount"]
        category = values.get("category") or transaction_services.learned_category(
            user, values["merchant"]
        )
        row = Transaction(
            user=user,
            account=account,
            currency=account.currency,
            date=values["date"],
            merchant_name=values["merchant"],
            amount=amount,
            category=category,
            kind=transaction_services.kind_for(amount, category),
            source=TransactionSource.MANUAL,
        )
        row.chosen_category = values.get("category")
        row.paid_cash = values.get("cash", False)
        return row

    def check(self, user, values):
        row = self.build(user, values)
        try:
            # A Cash account that comes with it isn't saved yet, so it can't be looked up.
            row.full_clean(exclude=["account"] if row.account._state.adding else None)
        except ValidationError as error:
            raise ProposalError(errors_text(error)) from None
        return row

    def check_draft(self, obj, earlier, today):
        def same(row):
            account = None if row.account._state.adding else row.account_id
            # The row's own merchant_key is only filled in when it's saved.
            return account, row.date, row.amount, merchant_key(row.merchant_name)

        if any(isinstance(d.obj, Transaction) and same(d.obj) == same(obj) for d in earlier):
            raise ProposalError(
                "You already proposed this transaction in this answer. Propose each one once; "
                "for two alike, propose their total."
            )

    def summary(self, obj):
        if obj.account._state.adding:
            return self._said(obj, " to a new Cash account")
        return self._said(obj, f" to {obj.account.name}")

    def model_summary(self, obj):
        return self._said(obj, " to a new Cash account" if obj.account._state.adding else "")

    def _said(self, obj, account=""):
        way = "spent" if obj.amount < 0 else "received"
        amount = cad(abs(obj.amount))
        return f"Add “{obj.merchant_name}”{account}: {amount} {way} on {day_text(obj.date)}"

    def preview(self, obj):
        rows = [
            ["Merchant", obj.merchant_name],
            ["Spent" if obj.amount < 0 else "Received", money_in(abs(obj.amount), obj.currency)],
            ["Date", day_text(obj.date)],
            ["Category", obj.category.name if obj.category else "Uncategorized"],
            ["Account type", obj.account.get_type_display()],  # the summary names it
        ]
        notes = ["The account's balance stays as it is: record a new one if it changed."]
        if obj.paid_cash and obj.account.type in (AccountType.CHEQUING, AccountType.SAVINGS):
            if cash_account(obj.user) is None:
                rows.append(["Paid in cash", "You have no Cash account; Tweak can add one"])
        if obj.account._state.adding:
            rows[-1] = ["New account", "Cash, kept by hand"]
            notes = [
                "The Cash account starts without a balance. Record how much cash you have on its "
                "page, if you want it counted."
            ]
        warnings = []
        that_day = Transaction.objects.for_user(obj.user).filter(account=obj.account, date=obj.date)
        key = merchant_key(obj.merchant_name)
        there = that_day.filter(merchant_key=key).first() if key else None
        if that_day.filter(amount=obj.amount).exists():
            warnings.append(
                "That account already has a transaction for this amount on this day. Reject "
                "this if it's the same one."
            )
        elif there:
            warnings.append(
                f"That account already has {there.merchant_name} for "
                f"{money_in(abs(there.amount), there.currency)} on this day. Confirming adds a "
                "second one."
            )
        return {"rows": rows, "months": [], "notes": notes, "warnings": warnings}

    def apply(self, actor, user, values):
        row = self.check(user, values)
        written = []
        if row.account._state.adding:
            row.account = banking_services.create_account(
                actor,
                user=user,
                source=row.account.source,
                name=row.account.name,
                type=row.account.type,
                currency=row.account.currency,
            )
            written = [("create", row.account)]
        saved = transaction_services.create_transaction(
            actor,
            account=row.account,
            merchant_name=row.merchant_name,
            amount=row.amount,
            category=row.chosen_category,
            date=row.date,
        )
        return [*written, ("create", saved)]

    def form(self, user, obj, data=None):
        from ..forms import TransactionProposalForm

        initial = {
            "account": None if obj.account._state.adding else obj.account,
            "date": obj.date,
            "merchant": obj.merchant_name,
            "direction": "spent" if obj.amount < 0 else "received",
            "amount": abs(obj.amount),
            "category": obj.chosen_category,
            "cash": obj.paid_cash and cash_account(user) is None,
        }
        return TransactionProposalForm(data, user=user, initial=initial)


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
        "Propose a category for transactions from find_transactions (by their refs); "
        'include_similar takes the same merchants\' other ones too ("all my Uber Eats"). Later '
        "ones follow. It's only a proposal: the user confirms it."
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
    said_rows = ("Category", "Transactions")
    about = ("transactions",)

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


def _filed_as(pair):
    """The categories a pair's halves are in now, less the transfer one."""
    halves = [half for half in (pair.out, pair.into) if half.category_id]
    return [h.category.name for h in halves if h.category.kind != CategoryKind.TRANSFER]


def _now(pair):
    filed = _filed_as(pair)
    return f" (now {' and '.join(dict.fromkeys(filed))})" if filed else ""


@dataclass
class OwnTransfers:
    """The pairs a set_own_account_matches proposal marks (nothing unsaved to clean)."""

    pairs: list

    def full_clean(self):
        pass


def _account_said(user, arguments, name):
    """The IDs of the accounts the user's own words for one could mean, or None when they
    didn't name one. The error never lists their accounts: the AI isn't told the names."""
    said = (arguments.get(name) or "").strip()
    if not said:
        return None
    found = accounts_called(user, said)
    if not found:
        raise ProposalError(
            f'None of the user\'s accounts goes by "{said}" in the app. Ask what they call it '
            "there, or leave it out to cover every account."
        )
    return {account.pk for account in found}


def _no_transfers(found, elsewhere, one=False):
    """Why none could be proposed (`transfers.Asked`), as the app knows it: never a guess."""
    said = []
    if found.marked:
        said.append(
            f"{found.marked} there {_is(found.marked)} marked as transfers already, so nothing "
            "about them counts as spending or income."
        )
    if found.dismissed:
        said.append(
            f"{found.dismissed} there {_is(found.dismissed)} left out because the user once "
            "said Not a transfer. To change that, they open the transaction and press Mark as a "
            "transfer."
        )
    if found.unclear:
        said.append(
            f"{found.unclear} there could go with more than one amount, so the app can't tell "
            "which belong together. The user opens the transaction, presses Mark as a transfer "
            "and picks the other side."
        )
    if not said:
        said.append(
            "The same amount has to leave one account and reach the other within "
            f"{transfers.TRANSFER_DAYS} days, and nothing there does: the other account's "
            "transactions for those days aren't in the app, or the two amounts differ. Once "
            "both sides are in, a transaction's own page has Mark as a transfer."
        )
    if elsewhere:
        where = "for other amounts or days" if one else "between other accounts"
        said.append(f"{elsewhere} {where} {_is(elsewhere)} waiting.")
    return " ".join(["No matching amounts are waiting there.", *said, "Tell the user just that."])


def _is(count):
    return "is" if count == 1 else "are"


class SetOwnAccountMatches(Kind):
    name = "set_own_account_matches"
    label = "Mark transfers between your accounts"
    description = (
        "Propose marking money the user moved between their own accounts (e-transfers from "
        'their BMO to their CIBC, "that wasn\'t pay, I moved it") so neither side counts as '
        "spending or income. The app finds both sides itself: call it once, straight away, "
        "without looking anything up. It's only a proposal: the user confirms it."
    )
    properties = {
        "from_account": {
            "type": "string",
            "maxLength": 60,
            "description": "Optional. The user's own words for where it left, e.g. BMO.",
        },
        "to_account": {
            "type": "string",
            "maxLength": 60,
            "description": "Optional. Their words for where it arrived.",
        },
        "amount": {**MONEY, "description": "Optional, if they name one."},
        "date": {**DATE, "description": "Optional, YYYY-MM-DD."},
    }
    # `transactions` is each transfer's two halves one after the other, the money out first.
    fields = {
        "from_account": "text",
        "to_account": "text",
        "amount": "money",
        "date": "date",
        "transactions": "transactions",
    }
    writes = (Transaction, TransferDismissal, Category)
    about = ("transactions",)

    def parse(self, user, arguments):
        left = _account_said(user, arguments, "from_account")
        reached = _account_said(user, arguments, "to_account")
        amount = optional(arguments, "amount", parse_money)
        day = optional(arguments, "date", parse_date, "date")

        def fits(pair):
            return (
                (left is None or pair.out.account_id in left)
                and (reached is None or pair.into.account_id in reached)
                and (amount is None or pair.amount == amount)
                and (day is None or day in (pair.out.date, pair.into.date))
            )

        found = transfers.asked_for(user, fits, draft_day())
        if not found.pairs:
            elsewhere = len(transfers.possible(user, draft_day()))
            raise ProposalError(_no_transfers(found, elsewhere, one=bool(amount or day)))
        pairs = found.pairs
        return {
            "from_account": arguments.get("from_account") or None,
            "to_account": arguments.get("to_account") or None,
            "amount": amount,
            "date": day,
            "transactions": [row for pair in pairs for row in (pair.out, pair.into)],
        }

    def build(self, user, values):
        rows = values["transactions"]
        pairs = [
            transfers.Pair(out, into)
            for out, into in zip(rows[::2], rows[1::2], strict=True)
            if out.transfer_pair_id is None and into.transfer_pair_id is None
        ]
        if not pairs:
            raise ProposalError("Those are already marked as transfers.")
        return OwnTransfers(pairs)

    def check_draft(self, obj, earlier, today):
        rows = {pk for pair in obj.pairs for pk in pair.ids}
        for draft in earlier:
            if isinstance(draft.obj, OwnTransfers) and any(
                not rows.isdisjoint(pair.ids) for pair in draft.obj.pairs
            ):
                raise ProposalError(
                    "You already proposed these in this answer. One call covers both sides."
                )

    def summary(self, obj):
        ends = {(pair.out.account, pair.into.account) for pair in obj.pairs}
        said = self.model_summary(obj)
        if len(ends) == 1:
            ((out, into),) = ends
            said += f", from {out} to {into}"
        return said

    def model_summary(self, obj):
        count = len(obj.pairs)
        return f"Mark {count} transfer{'s' * (count != 1)} between your own accounts"

    def preview(self, obj):
        shown = obj.pairs[:PREVIEW_ROWS]
        more = len(obj.pairs) - len(shown)
        count = str(len(obj.pairs))
        if len({pair.into.currency for pair in obj.pairs}) == 1:
            total = sum(pair.amount for pair in obj.pairs)
            count += f", {money_in(total, obj.pairs[0].into.currency)} in all"
        said = [
            f"{money_in(pair.amount, pair.into.currency)} on {day_text(pair.out.date)}"
            for pair in shown
        ]
        filed = sorted({name for pair in obj.pairs for name in _filed_as(pair)})
        notes = ["Both sides stop counting as spending and income. No money moves."]
        if filed:
            notes.append(f"They leave the category they're in now: {', '.join(filed)}.")
        return {
            "rows": [["Transfers", count]],
            # Only the user sees the accounts' names (`Draft.tool_result` leaves these out).
            "private_rows": [
                [text, f"{pair.out.account} → {pair.into.account}{_now(pair)}"]
                for text, pair in zip(said, shown, strict=True)
            ]
            + ([["And", f"{more} more"]] if more else []),
            "months": [],
            "notes": notes,
        }

    def apply(self, actor, user, values):
        change = self.check(user, values)
        transfers.mark(actor, change.pairs)
        rows = Transaction.objects.filter(pk__in=[pk for pair in change.pairs for pk in pair.ids])
        return [("update", row) for row in rows]

    def form(self, user, obj, data=None):
        from ..forms import OwnTransfersForm

        return OwnTransfersForm(data, user=user, pairs=obj.pairs)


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
        "e-transfer, named by the ref of one of their transactions from find_transactions "
        "(rows with person_transfer). All their transfers then show it as the merchant. Never a "
        "person's name. It's only a proposal: the user confirms it."
    )
    properties = {
        "ref": TRANSACTION_REF,
        "label": {"type": "string", "minLength": 1, "maxLength": 100},
    }
    required = ("ref", "label")
    fields = {"transaction": "transaction", "label": "text"}
    writes = (MerchantLabel, Transaction, MerchantRule)
    about = ("transaction",)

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
