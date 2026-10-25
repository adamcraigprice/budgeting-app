"""AI proposals: the only way the AI can change anything, and only once the user confirms.

The chat model may call a propose tool (`KINDS`: add an income period, add a recurring
expense, set a category's budget) with arguments under a strict schema. Here they're parsed
(money as text into Decimal, dates, category names into the user's own categories) and
validated by the model's own `full_clean`; anything missing or invalid goes back to the model
as an error to ask the user about, never filled in by guessing. A valid call becomes a pending
`AIProposal` with a summary and a preview computed in Python. The user confirms, tweaks (the
app's own form) or rejects it. Confirming applies it through the app's services in one
transaction, audited with actor AI and a link to the proposal.

No tool deletes anything or moves money: the kinds only add income periods and recurring
expenses and create or change a budget's amount, period and start."""

import json
import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.budgets import services as budget_services
from apps.budgets.models import Budget
from apps.budgets.periods import Period, Span
from apps.core import services as core_services
from apps.core.audit import Actor
from apps.planning import services as planning_services
from apps.planning.models import (
    Basis,
    ExpenseSource,
    IncomeKind,
    IncomePeriod,
    IncomeSource,
    RecurringExpense,
)
from apps.planning.schedule import Frequency
from apps.transactions.models import Category, CategoryKind

from .models import AIProposal, ProposalStatus

# Proposals one chat turn may make.
MAX_PER_TURN = 10
# Days a proposal waits for a decision before it expires.
EXPIRY_DAYS = 7
# Months of payments a preview lists.
PREVIEW_MONTHS = 12
# Category names listed back to the model when it names one the user doesn't have.
MAX_CATEGORY_NAMES = 40

AMOUNT = re.compile(r"^\d{1,12}(\.\d{1,2})?$")

MONEY = {
    "type": "string",
    "maxLength": 20,
    "description": 'CAD as digits with up to 2 decimals, e.g. "795.00". Only an amount the '
    "user gave.",
}
DATE = {"type": "string", "maxLength": 10, "description": "A date as YYYY-MM-DD."}
LABEL = {"type": "string", "minLength": 1, "maxLength": 80}
FREQUENCY = {
    "type": "string",
    "enum": list(Frequency.values),
    "description": "How often it's paid. semimonthly is twice a month, biweekly every 2 "
    "weeks, once a single payment on start_date.",
}


class ProposalError(Exception):
    """A propose call that can't become a proposal, or a proposal that can't be applied.
    `message` is fit to send back to the model and to show the user."""

    def __init__(self, message):
        super().__init__(message)
        self.message = message


def _money(value):
    text = value.strip().removeprefix("$").replace(",", "").strip()
    if not AMOUNT.match(text):
        raise ProposalError(
            "Amounts are CAD as digits with up to 2 decimals, like 795.00. Ask the user for "
            "the amount if they didn't give one."
        )
    amount = Decimal(text).quantize(Decimal("0.01"))
    if amount <= 0:
        raise ProposalError("Amounts must be more than 0.")
    return amount


def _date(value, name):
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ProposalError(f"{name} must be a date as YYYY-MM-DD.") from None


def _expense_category(user, name):
    """The user's own active expense category called `name` (any case)."""
    choices = Category.objects.for_user(user).filter(kind=CategoryKind.EXPENSE, archived=False)
    found = [c for c in choices if c.name.casefold() == name.strip().casefold()]
    if not found:
        names = sorted(c.name for c in choices)[:MAX_CATEGORY_NAMES]
        raise ProposalError(
            f"There's no expense category called \"{name.strip()}\". The user's expense "
            f"categories are: {', '.join(names) or 'none'}. Use one of these exactly, or ask "
            "the user which one they mean."
        )
    return found[0]


def _errors(error):
    """A model ValidationError as one line naming each field."""
    if hasattr(error, "message_dict"):
        parts = []
        for name, messages in error.message_dict.items():
            prefix = "" if name == "__all__" else f"{name}: "
            parts.append(prefix + " ".join(messages))
        return " ".join(parts)
    return " ".join(error.messages)


def cad(amount):
    """$1,234.50 (Decimal, never through float)."""
    return f"${amount.quantize(Decimal('0.01')):,}"


def _day(value):
    return f"{value:%b} {value.day}, {value.year}"


def _months_from(start, count):
    span = Span.containing(Period.MONTHLY, start)
    for _ in range(count):
        yield span
        span = span.next()


def _schedule(item):
    """Preview rows for a dated amount: when it's paid and what that comes to, month by
    month for up to PREVIEW_MONTHS from its start."""
    end = item.start_date if item.frequency == Frequency.ONCE else item.end_date
    months, payments, total = [], 0, Decimal("0.00")
    for span in _months_from(item.start_date, PREVIEW_MONTHS):
        if end is not None and span.start > end:
            break
        dates = item.payment_dates(span.start, span.end)
        if dates:
            months.append([f"{span.start:%b %Y}", len(dates), cad(item.amount * len(dates))])
            payments += len(dates)
            total += item.amount * len(dates)
    rows = [
        ["Each payment", cad(item.amount)],
        ["Paid", item.get_frequency_display()],
        ["First payment", _day(item.start_date)],
    ]
    if item.frequency != Frequency.ONCE:
        rows.append(["Until", _day(item.end_date) if item.end_date else "No end date"])
    shown = list(_months_from(item.start_date, PREVIEW_MONTHS))
    plural = "s" * (payments != 1)
    if end is not None and end <= shown[-1].end:
        rows.append(["In total", f"{cad(total)} over {payments} payment{plural}"])
    else:
        rows.append(
            [f"First {PREVIEW_MONTHS} months", f"{cad(total)} over {payments} payment{plural}"]
        )
    return {"rows": rows, "months": months, "notes": []}


# --- The kinds of proposal ---


class Kind:
    """One propose tool. `parse` turns the model's arguments into model field values, `build`
    makes the (unsaved) object they describe and validates it, `summary` and `preview` say
    what confirming will do, `apply` does it through the app's services."""

    name = ""
    label = ""
    description = ""
    properties = {}
    required = ()
    # Field name -> "money" | "date" | "category" | "text" | "bool", for storing values.
    fields = {}

    def tool(self):
        return {
            "name": self.name,
            "description": self.description,
            "parameters": {
                "type": "object",
                "properties": self.properties,
                "required": list(self.required),
                "additionalProperties": False,
            },
        }

    def parse(self, user, arguments):
        raise NotImplementedError

    def build(self, user, values):
        raise NotImplementedError

    def summary(self, obj):
        raise NotImplementedError

    def preview(self, obj):
        raise NotImplementedError

    def apply(self, actor, user, values):
        raise NotImplementedError

    def form(self, user, obj, data=None):
        raise NotImplementedError

    def check(self, user, values):
        """The object these values describe, validated, or ProposalError."""
        obj = self.build(user, values)
        try:
            obj.full_clean()
        except ValidationError as error:
            raise ProposalError(_errors(error)) from None
        return obj

    # Values as stored JSON and back.

    def dump(self, values):
        out = {}
        for name, value in values.items():
            kind = self.fields[name]
            if value is None:
                out[name] = None
            elif kind == "money":
                out[name] = str(value)
            elif kind == "date":
                out[name] = value.isoformat()
            elif kind == "category":
                out[name] = str(value.pk)
            else:
                out[name] = value
        return out

    def load(self, user, data):
        values = {}
        for name, value in data.items():
            kind = self.fields[name]
            if value is None:
                values[name] = None
            elif kind == "money":
                values[name] = Decimal(value)
            elif kind == "date":
                values[name] = date.fromisoformat(value)
            elif kind == "category":
                category = Category.objects.for_user(user).filter(pk=value).first()
                if category is None:
                    raise ProposalError("Its category no longer exists.")
                values[name] = category
            else:
                values[name] = value
        return values


class AddIncomePeriod(Kind):
    name = "add_income_period"
    label = "Add income"
    description = (
        "Propose adding pay the user told you about (a job, co-op term, side work or a "
        "one-off) to their plan. It's only a proposal: the user confirms it in the app. Use "
        "only what the user said; if the amount, whether it's gross or net, how often it's "
        "paid or the first payday is missing, ask them instead of guessing."
    )
    properties = {
        "label": {**LABEL, "description": 'What the pay is, e.g. "Co-op at Shopify".'},
        "kind": {"type": "string", "enum": list(IncomeKind.values)},
        "amount": {**MONEY, "description": f"Each payment. {MONEY['description']}"},
        "basis": {
            "type": "string",
            "enum": list(Basis.values),
            "description": "gross is before tax, net is take-home.",
        },
        "frequency": FREQUENCY,
        "start_date": {**DATE, "description": "The first payday (YYYY-MM-DD)."},
        "end_date": {
            **DATE,
            "description": "Optional. The last day of the job or term (YYYY-MM-DD).",
        },
    }
    required = ("label", "kind", "amount", "basis", "frequency", "start_date")
    fields = {
        "label": "text",
        "kind": "text",
        "amount": "money",
        "basis": "text",
        "frequency": "text",
        "start_date": "date",
        "end_date": "date",
    }

    def parse(self, user, arguments):
        return {
            "label": arguments["label"].strip(),
            "kind": arguments["kind"],
            "amount": _money(arguments["amount"]),
            "basis": arguments["basis"],
            "frequency": arguments["frequency"],
            "start_date": _date(arguments["start_date"], "start_date"),
            "end_date": (
                _date(arguments["end_date"], "end_date") if arguments.get("end_date") else None
            ),
        }

    def build(self, user, values):
        return IncomePeriod(user=user, source=IncomeSource.AI, **values)

    def summary(self, obj):
        return (
            f"Add income “{obj.label}”: {cad(obj.amount)} "
            f"{obj.get_basis_display().split(' (')[0].lower()}, "
            f"{obj.get_frequency_display().lower()}"
        )

    def preview(self, obj):
        data = _schedule(obj)
        data["rows"][:0] = [["Income", obj.label], ["Kind", obj.get_kind_display()]]
        data["rows"].insert(3, ["Amount is", obj.get_basis_display()])
        if obj.basis == Basis.GROSS:
            data["notes"].append(
                "Gross pay: the monthly plan counts it after estimated tax, CPP and EI."
            )
        return data

    def apply(self, actor, user, values):
        return [
            ("create", planning_services.create_income(actor, source=IncomeSource.AI, **values))
        ]

    def form(self, user, obj, data=None):
        from apps.planning.forms import IncomePeriodForm

        return IncomePeriodForm(data, instance=obj, user=user)


class AddRecurringExpense(Kind):
    name = "add_recurring_expense"
    label = "Add a recurring expense"
    description = (
        "Propose adding a planned cost that repeats (rent, a phone plan, tuition) or a one-off "
        "planned cost to the user's plan. It's only a proposal: the user confirms it in the "
        "app. Use only what the user said; if the amount, how often or the first payment date "
        "is missing, ask them instead of guessing."
    )
    properties = {
        "label": {**LABEL, "description": 'What it is, e.g. "Rent".'},
        "amount": {**MONEY, "description": f"Each payment. {MONEY['description']}"},
        "frequency": FREQUENCY,
        "start_date": {**DATE, "description": "The first payment date (YYYY-MM-DD)."},
        "end_date": {**DATE, "description": "Optional. The last payment date (YYYY-MM-DD)."},
        "category": {
            "type": "string",
            "maxLength": 60,
            "description": "Optional. One of the user's expense category names, exactly.",
        },
        "is_subscription": {"type": "boolean"},
    }
    required = ("label", "amount", "frequency", "start_date")
    fields = {
        "label": "text",
        "amount": "money",
        "frequency": "text",
        "start_date": "date",
        "end_date": "date",
        "category": "category",
        "merchant": "text",
        "is_subscription": "bool",
    }

    def parse(self, user, arguments):
        category = arguments.get("category", "").strip()
        return {
            "label": arguments["label"].strip(),
            "amount": _money(arguments["amount"]),
            "frequency": arguments["frequency"],
            "start_date": _date(arguments["start_date"], "start_date"),
            "end_date": (
                _date(arguments["end_date"], "end_date") if arguments.get("end_date") else None
            ),
            "category": _expense_category(user, category) if category else None,
            "is_subscription": arguments.get("is_subscription", False),
        }

    def build(self, user, values):
        return RecurringExpense(user=user, source=ExpenseSource.AI, **values)

    def summary(self, obj):
        return (
            f"Add the expense “{obj.label}”: {cad(obj.amount)} "
            f"{obj.get_frequency_display().lower()}"
        )

    def preview(self, obj):
        data = _schedule(obj)
        data["rows"].insert(0, ["Expense", obj.label])
        if obj.category_id:
            data["rows"].append(["Category", obj.category.name])
            top = obj.category.parent or obj.category
            budget = Budget.objects.filter(user_id=obj.user_id, category=top).first()
            if budget:
                data["notes"].append(
                    f"Counts inside your {top.name} budget in the monthly plan rather than "
                    "adding to it."
                )
        if obj.is_subscription:
            data["rows"].append(["Subscription", "Yes"])
        return data

    def apply(self, actor, user, values):
        expense = planning_services.create_expense(actor, source=ExpenseSource.AI, **values)
        return [("create", expense)]

    def form(self, user, obj, data=None):
        from apps.planning.forms import RecurringExpenseForm

        return RecurringExpenseForm(data, instance=obj, user=user)


class SetCategoryBudget(Kind):
    name = "set_category_budget"
    label = "Set a budget"
    description = (
        "Propose a budget for one expense category: a new one, or a new amount or period for "
        "the one it has. It's only a proposal: the user confirms it in the app. Use only an "
        "amount the user gave or agreed to."
    )
    properties = {
        "category": {
            "type": "string",
            "minLength": 1,
            "maxLength": 60,
            "description": "One of the user's expense category names, exactly.",
        },
        "amount": {**MONEY, "description": f"The budget per period. {MONEY['description']}"},
        "period": {"type": "string", "enum": list(Period.values)},
        "start_date": {
            **DATE,
            "description": "Optional. When a new budget starts (default today); an existing "
            "budget keeps its start unless given.",
        },
    }
    required = ("category", "amount", "period")
    fields = {"category": "category", "amount": "money", "period": "text", "start_date": "date"}

    def parse(self, user, arguments):
        values = {
            "category": _expense_category(user, arguments["category"]),
            "amount": _money(arguments["amount"]),
            "period": arguments["period"],
        }
        if arguments.get("start_date"):
            values["start_date"] = _date(arguments["start_date"], "start_date")
        return values

    def existing(self, user, category):
        return Budget.objects.for_user(user).filter(category=category).first()

    def build(self, user, values):
        budget = self.existing(user, values["category"])
        if budget is None:
            values = {**values}
            if not values.get("start_date"):
                values.pop("start_date", None)
            return Budget(user=user, **values)
        budget.current = (budget.amount, budget.period)
        for name, value in values.items():
            if value is not None:
                setattr(budget, name, value)
        return budget

    def summary(self, obj):
        per = obj.get_period_display().lower()
        return f"Set the {obj.category.name} budget to {cad(obj.amount)} {per}"

    def preview(self, obj):
        rows = [
            ["Category", obj.category.name],
            ["Budget", f"{cad(obj.amount)} {obj.get_period_display().lower()}"],
        ]
        notes = []
        current = getattr(obj, "current", None)
        if current:
            amount, period = current
            rows.append(["Now", f"{cad(amount)} {Period(period).label.lower()}"])
            notes.append("Changes the budget this category already has.")
        else:
            rows.append(["Now", "No budget"])
        rows.append(["Starts", _day(obj.start_date)])
        return {"rows": rows, "months": [], "notes": notes}

    def apply(self, actor, user, values):
        budget = self.existing(user, values["category"])
        if budget is None:
            fields = {k: v for k, v in values.items() if v is not None}
            return [("create", budget_services.create_budget(actor, **fields))]
        fields = {k: v for k, v in values.items() if k != "category" and v is not None}
        return [("update", budget_services.update_budget(actor, budget, **fields))]

    def form(self, user, obj, data=None):
        from .forms import BudgetProposalForm

        return BudgetProposalForm(data, instance=obj, user=user)


KINDS = {
    kind.name: kind for kind in (AddIncomePeriod(), AddRecurringExpense(), SetCategoryBudget())
}
TOOLS = [kind.tool() for kind in KINDS.values()]


# --- Drafts (during a chat turn) and saved proposals ---


@dataclass
class Draft:
    """A propose call that passed every check, before the turn's answer saves it."""

    kind: Kind
    values: dict
    summary: str
    preview: dict

    def tool_result(self):
        """What the model is told: the proposal waits for the user, with its preview."""
        return {
            "status": "Proposed. Nothing has changed yet: the user confirms, tweaks or "
            "rejects it in the app.",
            "summary": self.summary,
            "preview": self.preview,
        }


def draft(user, name, arguments):
    """A Draft for one propose call, or ProposalError saying what's wrong."""
    kind = KINDS.get(name)
    if kind is None:
        raise ProposalError("Unknown tool.")
    values = kind.parse(user, arguments)
    obj = kind.check(user, values)
    return Draft(kind, values, kind.summary(obj), kind.preview(obj))


def save(user, conversation, message, drafts):
    """Saves a turn's drafts as pending proposals (written by the system, not audited: they
    change nothing until confirmed)."""
    return [
        AIProposal.objects.create(
            user=user,
            conversation=conversation,
            message=message,
            tool=d.kind.name,
            summary=d.summary,
            args=json.dumps(d.kind.dump(d.values)),
            preview=json.dumps(d.preview),
        )
        for d in drafts
    ]


def expire_stale(user, now=None):
    """Marks the user's proposals left pending for EXPIRY_DAYS as expired."""
    now = now or timezone.now()
    return (
        AIProposal.objects.for_user(user)
        .filter(status=ProposalStatus.PENDING, created_at__lt=now - timedelta(days=EXPIRY_DAYS))
        .update(status=ProposalStatus.EXPIRED, decided_at=now)
    )


def kind_of(proposal):
    kind = KINDS.get(proposal.tool)
    if kind is None:
        raise ProposalError("This kind of proposal can't be applied any more.")
    return kind


def review(proposal):
    """(object, summary, preview) for the proposal against today's data, or ProposalError
    (a category deleted since, a budget that changed, and so on)."""
    kind = kind_of(proposal)
    values = kind.load(proposal.user, proposal.args_data)
    obj = kind.check(proposal.user, values)
    return obj, kind.summary(obj), kind.preview(obj)


def _decide(proposal, user):
    """The proposal, locked, if `user` may still decide it; else ValidationError."""
    locked = AIProposal.objects.select_for_update().get(pk=proposal.pk)
    if locked.user_id != user.pk:
        raise ValidationError("This proposal isn't yours.")
    if locked.status != ProposalStatus.PENDING:
        raise ValidationError(f"This proposal is already {locked.get_status_display().lower()}.")
    return locked


def confirm(user, proposal):
    """Applies the proposal through the services in one transaction, as the AI (each write's
    AuditEvent links the proposal), and records the user's confirmation. Raises
    ValidationError (nothing changed) when it can't be applied."""
    expire_stale(user)
    try:
        with transaction.atomic():
            locked = _decide(proposal, user)
            kind = kind_of(locked)
            values = kind.load(user, locked.args_data)
            obj = kind.check(user, values)
            written = kind.apply(Actor.ai(user, locked), user, values)
            core_services.update(
                Actor.for_user(user),
                locked,
                status=ProposalStatus.CONFIRMED,
                decided_at=timezone.now(),
                summary=kind.summary(obj),
                preview=json.dumps(kind.preview(obj)),
                applied=[
                    {"type": o._meta.label_lower, "id": str(o.pk), "action": action}
                    for action, o in written
                ],
            )
    except ProposalError as error:
        raise ValidationError(error.message) from None
    except ValidationError as error:
        raise ValidationError(_errors(error)) from None
    return locked


def reject(user, proposal):
    with transaction.atomic():
        locked = _decide(proposal, user)
        return core_services.update(
            Actor.for_user(user),
            locked,
            status=ProposalStatus.REJECTED,
            decided_at=timezone.now(),
        )


def tweak_form(proposal, data=None):
    """The app's own form for the proposal's object, filled with the proposal's values."""
    kind = kind_of(proposal)
    values = kind.load(proposal.user, proposal.args_data)
    return kind.form(proposal.user, kind.build(proposal.user, values), data)


def tweak(user, proposal, form):
    """Saves the user's changes from a valid `tweak_form` onto the pending proposal (audited
    as the user); it still waits for Confirm."""
    kind = kind_of(proposal)
    with transaction.atomic():
        locked = _decide(proposal, user)
        values = kind.load(user, locked.args_data)
        values.update({k: v for k, v in form.model_data().items() if k in kind.fields})
        obj = kind.check(user, values)
        return core_services.update(
            Actor.for_user(user),
            locked,
            args=json.dumps(kind.dump(values)),
            summary=kind.summary(obj),
            preview=json.dumps(kind.preview(obj)),
            tweaked=True,
        )


def present(proposal):
    """Sets what a page shows for the proposal: a pending one is reviewed against today's
    data (`shown_summary`, `shown_preview`, or `problem` when it can't be applied as it is);
    a decided one shows what was stored."""
    proposal.problem = ""
    proposal.shown_summary = proposal.summary
    proposal.shown_preview = proposal.preview_data
    if proposal.status == ProposalStatus.PENDING:
        try:
            _obj, proposal.shown_summary, proposal.shown_preview = review(proposal)
        except ProposalError as error:
            proposal.problem = error.message
    return proposal
