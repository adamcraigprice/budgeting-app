"""Proposal kinds that delete (decisions.md, "AI-first data entry" and "Delete proposals"):
`delete_item` deletes one row named by its ref (income or a recurring expense, a budget, a goal
or sinking fund, a term, a trip, a transaction the user added by hand), `delete_merchant_label`
an e-transfer person's label and `delete_room_or_tuition` the room or tuition entered for a year.

Each preview says what goes with the row and what stays, and, for what the monthly plan counts,
the plan's change without it (`planning.plan.compare` with the row marked `removed`). A delete is
shown in red, confirmed on its own and never part of a bundle's Confirm all (`proposals`), and
writes only through the app's own delete services. Accounts and categories are archived
(`end_account`, `end_category`), never deleted; nothing moves money."""

from dataclasses import dataclass

from django.utils import timezone

from apps.budgets import funds as budget_funds
from apps.budgets import services as budget_services
from apps.budgets.models import Budget, FundAdjustment, RolloverEntry, SinkingFund
from apps.planning import services as planning_services
from apps.planning.models import (
    ContributionRoom,
    IncomePeriod,
    RecurringExpense,
    RoomKind,
    Term,
    Trip,
    TuitionYear,
)
from apps.planning.plan import compare
from apps.planning.schedule import Frequency
from apps.transactions import labels
from apps.transactions import services as transaction_services
from apps.transactions.models import (
    MerchantLabel,
    Transaction,
    TransactionSource,
    merchant_key,
)

from .. import refs
from .base import Kind, ProposalError, cad, day_text, signed
from .registered import _year
from .transactions import TRANSACTION_REF, _merchant, _missing_rows
from .trips import _left_out, _others

NOTHING_TO_TWEAK = "A delete has nothing to tweak: confirm or reject it."
PLAN_NOTE = "The plan's change is worked out by the app over the next 12 months."


def _once(obj, earlier):
    """Refuses a delete of a row the turn already proposed something for."""
    if any(type(d.obj) is type(obj) and d.obj.pk == obj.pk for d in earlier):
        raise ProposalError(
            "You already proposed a change to this in this answer. Propose each row's change once."
        )


def _plan_rows(obj, today):
    """The monthly plan's change without `obj` (as `build` made it, marked `removed`), as
    preview rows."""
    obj.removed = True
    result = compare(obj.user, [obj], today or timezone.localdate())
    if not result.changed:
        return [["Projected savings", "No change in the next 12 months"]]
    return [
        ["Projected savings a month", f"{signed(result.average_change)} on average"],
        [f"Projected savings over {len(result.months)} months", signed(result.total_change)],
    ]


def _dates(start, end):
    return f"{day_text(start)} to {day_text(end) if end else 'no end date'}"


@dataclass(frozen=True)
class Target:
    """One kind of row `delete_item` deletes: its ref type, the read tool that hands the ref
    out, what it's called and whether the monthly plan counts it."""

    ref_type: str
    tool: str
    what: str
    plan: bool = False

    def rows(self, user):
        """The user's own rows of this type a delete may name."""
        return refs.TYPES[self.ref_type].rows(user)

    def name(self, obj):
        return str(obj)

    def summary(self, obj):
        return f"Delete {self.what} “{self.name(obj)}”"

    def model_summary(self, obj):
        return f"Delete {self.what} {refs.ref(obj)}"

    def details(self, obj, today):
        """(rows, notes) for the preview, besides the plan's change."""
        return [], []

    def apply(self, actor, obj):
        raise NotImplementedError


class IncomeTarget(Target):
    def name(self, obj):
        return obj.label

    def details(self, obj, today):
        if obj.frequency == Frequency.ONCE:
            rows = [["Payment", f"{cad(obj.amount)} once, on {day_text(obj.start_date)}"]]
        else:
            rows = [
                ["Each payment", f"{cad(obj.amount)} {obj.get_frequency_display().lower()}"],
                ["Dates", _dates(obj.start_date, obj.end_date)],
            ]
        return rows, ["Pay already received stays in your transactions; only the plan changes."]

    def apply(self, actor, obj):
        planning_services.delete_income(actor, obj)
        return [("delete", obj)]


class ExpenseTarget(IncomeTarget):
    def details(self, obj, today):
        rows, _ = super().details(obj, today)
        if obj.merchant:
            paid = Transaction.objects.for_user(obj.user).filter(
                merchant_key=merchant_key(obj.merchant)
            )
            count = paid.count()
            rows.append(["Past payments", f"{count} transaction{'s' * (count != 1)} (they stay)"])
        notes = ["Payments already made stay in your transactions; only the plan changes."]
        return rows, notes

    def apply(self, actor, obj):
        planning_services.delete_expense(actor, obj)
        return [("delete", obj)]


class BudgetTarget(Target):
    def name(self, obj):
        return obj.category.name

    def summary(self, obj):
        period = obj.get_period_display().lower()
        return f"Delete the {obj.category.name} budget ({cad(obj.amount)} {period})"

    def model_summary(self, obj):
        return self.summary(obj)

    def details(self, obj, today):
        rows = [
            ["Category", obj.category.name],
            ["Budget", f"{cad(obj.amount)} {obj.get_period_display().lower()}"],
        ]
        settled = obj.rollover_entries.count()
        if settled:
            plural = "s" * (settled != 1)
            rows.append(["Rollover history", f"{settled} settled period{plural} (deleted with it)"])
        notes = [f"Spending in {obj.category.name} stays; it's just no longer budgeted."]
        return rows, notes

    def apply(self, actor, obj):
        settled = list(obj.rollover_entries.all())
        budget_services.delete_budget(actor, obj)
        return [("delete", obj)] + [("delete", entry) for entry in settled]


class FundTarget(Target):
    def name(self, obj):
        return obj.name

    def details(self, obj, today):
        status = budget_funds.Book(obj.user, today or timezone.localdate()).status_of(obj)
        rows = [
            ["Target", f"{cad(obj.target_amount)} by {day_text(obj.target_date)}"],
            ["Saved so far", cad(status.saved)],
        ]
        adjustments = obj.adjustments.count()
        if adjustments:
            entries = "entries" if adjustments != 1 else "entry"
            rows.append(["Added or taken out", f"{adjustments} {entries} (deleted with it)"])
        if obj.account_id:
            rows.append(["Linked account", "Stays as it is"])
        notes = [
            "Nothing moves money: what's in your accounts stays where it is. The plan stops "
            "putting money by for it."
        ]
        return rows, notes

    def apply(self, actor, obj):
        adjustments = list(obj.adjustments.all())
        budget_services.delete_fund(actor, obj)
        return [("delete", obj)] + [("delete", a) for a in adjustments]


class TermTarget(Target):
    def name(self, obj):
        return obj.name

    def details(self, obj, today):
        linked = obj.incomeperiods.count() + obj.recurringexpenses.count()
        rows = [
            ["Dates", _dates(obj.start_date, obj.end_date)],
            ["Linked income and expenses", f"{linked} (they stay in the plan, unlinked)"],
        ]
        return rows, ["Only the term goes: the plan's numbers don't change."]

    def apply(self, actor, obj):
        planning_services.delete_term(actor, obj)
        return [("delete", obj)]


class TripTarget(Target):
    """A trip: its name never reaches the AI (decisions.md, "Trip details")."""

    def name(self, obj):
        return obj.name

    def details(self, obj, today):
        totals = _left_out(obj.user, obj, _others(obj.user, obj))
        rows = [
            ["Dates", _dates(obj.start_date, obj.end_date)],
            ["Left out of forecasts now", cad(totals.amount)],
        ]
        notes = [
            "Its expenses stay, and go back to the automatic one-off rule (large purchases "
            "only); ones you marked yourself keep your choice."
        ]
        return rows, notes

    def apply(self, actor, obj):
        planning_services.delete_trip(actor, obj)
        return [("delete", obj)]


class TransactionTarget(Target):
    def rows(self, user):
        return super().rows(user).filter(source=TransactionSource.MANUAL)

    def name(self, obj):
        return f"{_merchant(obj)} {cad(obj.amount)} on {day_text(obj.date)}"

    def model_summary(self, obj):
        return self.summary(obj)

    def details(self, obj, today):
        rows = [
            ["Date", day_text(obj.date)],
            ["Merchant", _merchant(obj)],
            ["Amount", f"{cad(obj.amount)} {obj.currency}"],
            ["Category", obj.category.name if obj.category_id else "Uncategorized"],
        ]
        notes = ["Spending totals and the account's transactions no longer count it."]
        if obj.transfer_pair_id:
            notes.append("It's half of a transfer: the other half stays, unlinked.")
        return rows, notes

    def apply(self, actor, obj):
        pair = obj.transfer_pair
        transaction_services.delete_transaction(actor, obj)
        return [("delete", obj)] + ([("update", pair)] if pair else [])


TARGETS = {
    t.ref_type: t
    for t in (
        IncomeTarget("income", "get_plan_items", "income", plan=True),
        ExpenseTarget("expense", "get_plan_items", "the recurring expense", plan=True),
        BudgetTarget("budget", "get_budgets", "the budget", plan=True),
        FundTarget("goal", "get_goals_and_funds", "the goal", plan=True),
        FundTarget("fund", "get_goals_and_funds", "the sinking fund", plan=True),
        TermTarget("term", "get_terms", "the term"),
        TripTarget("trip", "get_trips", "the trip"),
        TransactionTarget("transaction", "find_transactions", "the transaction"),
    )
}
BY_PREFIX = {refs.TYPES[key].prefix: target for key, target in TARGETS.items()}
# Refs a delete never takes: these rows are archived instead.
ARCHIVE_ONLY = {"acct": "end_account", "cat": "end_category"}


def target_of(obj):
    """The Target for a row `delete_item` names."""
    return TARGETS[refs.type_name(obj)]


class DeleteItem(Kind):
    name = "delete_item"
    label = "Delete"
    description = (
        "Propose deleting one row by its ref: income or a recurring expense (get_plan_items), "
        "a budget (get_budgets), a goal or sinking fund (get_goals_and_funds), a term "
        "(get_terms), a trip (get_trips) or a transaction the user added by hand "
        "(find_transactions). Only when "
        "the user asks to delete or remove it; ask which when several could match. It's only "
        "a proposal: the user confirms each delete on its own."
    )
    properties = {
        "ref": {
            "type": "string",
            "maxLength": 20,
            "description": 'Its ref from a read tool, e.g. "exp-abcdefgh".',
        }
    }
    required = ("ref",)
    fields = {"row": "row"}
    writes = (
        IncomePeriod,
        RecurringExpense,
        Budget,
        RolloverEntry,
        SinkingFund,
        FundAdjustment,
        Term,
        Trip,
        Transaction,
    )

    def parse(self, user, arguments):
        value = (arguments.get("ref") or "").strip().lower()
        prefix = value.split("-", 1)[0]
        if prefix in ARCHIVE_ONLY:
            raise ProposalError(
                f"Accounts and categories can't be deleted, only archived ({ARCHIVE_ONLY[prefix]}"
                "), which keeps their history."
            )
        target = BY_PREFIX.get(prefix)
        if target is None:
            raise ProposalError(
                "That isn't a ref delete_item takes. Use a ref from get_plan_items, get_budgets, "
                "get_goals_and_funds, get_terms, get_trips or find_transactions."
            )
        row = refs.find(user, target.ref_type, value, target.rows(user))
        if row is None:
            if target.ref_type == "transaction" and refs.find(user, "transaction", value):
                raise ProposalError(
                    "Only transactions the user added by hand can be deleted. Imported and "
                    "synced ones go by undoing their import; say they can do that in the app."
                )
            raise ProposalError(
                f"There's no {target.what.removeprefix('the ')} with that ref. Call "
                f"{target.tool} for the refs, or ask the user which one they mean."
            )
        return {"row": row}

    def build(self, user, values):
        row = values["row"]
        found = type(row).objects.get(pk=row.pk)
        found.removed = True
        return found

    def check(self, user, values):
        """The stored row, as it is: nothing about it changes, so there's nothing to validate."""
        return self.build(user, values)

    def check_draft(self, obj, earlier, today):
        _once(obj, earlier)

    def summary(self, obj):
        return target_of(obj).summary(obj)

    def model_summary(self, obj):
        return target_of(obj).model_summary(obj)

    def preview(self, obj):
        return self.preview_on(obj)

    def preview_on(self, obj, today=None):
        target = target_of(obj)
        rows, notes = target.details(obj, today)
        if target.plan:
            rows += _plan_rows(obj, today)
            notes.append(PLAN_NOTE)
        return {"rows": rows, "months": [], "notes": notes}

    def apply(self, actor, user, values):
        row = values["row"]
        found = type(row).objects.get(pk=row.pk)
        return target_of(found).apply(actor, found)

    def form(self, user, obj, data=None):
        raise ProposalError(NOTHING_TO_TWEAK)

    # The row is stored by its type and id.

    def dump(self, values):
        row = values["row"]
        return {"row": {"type": refs.type_name(row), "id": str(row.pk)}}

    def load(self, user, data):
        stored = data.get("row") or {}
        target = TARGETS.get(stored.get("type"))
        row = target.rows(user).filter(pk=stored.get("id")).first() if target else None
        if row is None:
            raise ProposalError("It no longer exists, or can't be deleted any more.")
        return {"row": row}


class DeleteMerchantLabel(Kind):
    name = "delete_merchant_label"
    label = "Delete an e-transfer label"
    description = (
        "Propose deleting the label of the person on an e-transfer, named by one of their "
        "transactions' refs from find_transactions; their transfers go back to the bank's "
        "wording. It's only a proposal: the user confirms it in the app."
    )
    properties = {"ref": TRANSACTION_REF}
    required = ("ref",)
    fields = {"label": "label"}
    writes = (MerchantLabel, Transaction)

    def parse(self, user, arguments):
        row = refs.find(user, "transaction", arguments["ref"])
        if row is None:
            raise _missing_rows()
        chash = labels.counterparty_hash(row.raw_description)
        label = MerchantLabel.objects.for_user(user).filter(counterparty_hash=chash).first()
        if not chash or label is None:
            raise ProposalError("That transaction's person has no label to delete.")
        return {"label": label}

    def build(self, user, values):
        return MerchantLabel.objects.get(pk=values["label"].pk)

    def check(self, user, values):
        return self.build(user, values)

    def check_draft(self, obj, earlier, today):
        if any(isinstance(d.obj, MerchantLabel) and d.obj.pk == obj.pk for d in earlier):
            raise ProposalError("You already proposed a change to this label in this answer.")

    def summary(self, obj):
        return f"Delete the e-transfer label “{obj.label}”"

    def preview(self, obj):
        count = transaction_services.label_rows(obj).count()
        rows = [
            ["Label", obj.label],
            ["Transactions it renames back", str(count)],
        ]
        notes = [
            "Their transfers go back to the bank's wording (“E-transfer (sent)” or "
            "similar). The transactions themselves stay."
        ]
        return {"rows": rows, "months": [], "notes": notes}

    def apply(self, actor, user, values):
        label = MerchantLabel.objects.get(pk=values["label"].pk)
        renamed = list(transaction_services.label_rows(label))
        transaction_services.delete_label(actor, label)
        return [("delete", label)] + [("update", row) for row in renamed]

    def form(self, user, obj, data=None):
        raise ProposalError(NOTHING_TO_TWEAK)


TUITION = "tuition"


class DeleteRoomOrTuition(Kind):
    name = "delete_room_or_tuition"
    label = "Delete room or tuition"
    description = (
        "Propose deleting the contribution room the user entered for an account type and year, "
        "or a year's tuition (T2202). It's only a proposal: the user confirms it in the app."
    )
    properties = {
        "entry": {"type": "string", "enum": [*RoomKind.values, TUITION]},
        "year": {"type": "integer", "minimum": 2000, "maximum": 2100},
    }
    required = ("entry", "year")
    fields = {"entry": "text", "year": "int"}
    writes = (ContributionRoom, TuitionYear)

    def parse(self, user, arguments):
        values = {"entry": arguments["entry"], "year": _year(arguments, "year", 2000, 2100)}
        self.build(user, values)
        return values

    def build(self, user, values):
        """The stored row the values name, or ProposalError when there's none (any more)."""
        entry, year = values["entry"], values["year"]
        if entry == TUITION:
            row = TuitionYear.objects.for_user(user).filter(year=year).first()
            if row is None:
                raise ProposalError(f"There's no tuition entered for {year}.")
            return row
        if entry not in RoomKind.values:
            raise ProposalError("entry must be tfsa, fhsa, rrsp or tuition.")
        row = ContributionRoom.objects.for_user(user).filter(kind=entry, year=year).first()
        if row is None:
            raise ProposalError(
                f"There's no {RoomKind(entry).label} room entered for {year} (an estimate "
                "can't be deleted). Call get_contribution_room to check."
            )
        return row

    def check(self, user, values):
        return self.build(user, values)

    def check_draft(self, obj, earlier, today):
        _once(obj, earlier)

    def summary(self, obj):
        if isinstance(obj, TuitionYear):
            return f"Delete the tuition entered for {obj.year} ({cad(obj.tuition)})"
        return f"Delete the {obj.get_kind_display()} room entered for {obj.year} ({cad(obj.room)})"

    def preview(self, obj):
        if isinstance(obj, TuitionYear):
            rows = [["Year", str(obj.year)], ["Tuition", cad(obj.tuition)]]
            if obj.carried_forward is not None:
                rows.append(["Carried forward", cad(obj.carried_forward)])
            notes = [
                f"The net pay estimate stops counting this tuition credit for {obj.year} and "
                "what it carries into later years."
            ]
        else:
            rows = [
                ["Account type", obj.get_kind_display()],
                ["Year", str(obj.year)],
                ["Room", cad(obj.room)],
            ]
            notes = [
                f"The app goes back to its own estimate of {obj.get_kind_display()} room for "
                f"{obj.year}. CRA's figure is the one that counts."
            ]
        return {"rows": rows, "months": [], "notes": notes}

    def apply(self, actor, user, values):
        row = self.build(user, values)
        if isinstance(row, TuitionYear):
            planning_services.delete_tuition(actor, row)
        else:
            planning_services.delete_room(actor, row)
        return [("delete", row)]

    def form(self, user, obj, data=None):
        raise ProposalError(NOTHING_TO_TWEAK)
