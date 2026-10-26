"""AI proposals: the only way the AI can change anything, and only once the user confirms.

The chat model may call a propose tool (`KINDS`: add an income period, add a recurring expense,
set a category's budget, add a savings goal, change a goal's target or date) with arguments
under a strict schema. Here they're parsed (money as text into Decimal, dates, category names
into the user's own categories) and validated by the model's own `full_clean`; anything missing
or invalid goes back to the model as an error to ask the user about, never filled in by
guessing. A valid call becomes a pending `AIProposal` with a summary and a preview computed in
Python. The user confirms, tweaks (the app's own form) or rejects it. Confirming applies it
through the app's services in one transaction, audited with actor AI and a link to the proposal.

The proposals from one chat answer form a `ProposalBundle` ("new co-op Jan-April plus rent until
April" is two proposals, one bundle) whose preview is the effect on projected monthly savings,
worked out by the monthly plan (`planning.plan.compare`: gross pay after estimated deductions)
as if they were all confirmed. Confirm all applies every pending one in one transaction.

No tool deletes anything or moves money: the kinds only add income periods, recurring
expenses and savings goals, create or change a budget's amount, period and start, and change a
goal's target amount and date. The AI never sees a goal's name: `update_goal` names the goal by
the opaque `goal_ref` the read tool `get_goals_and_funds` gives (`budgets.funds.goal_ref`),
checked here to be one of the user's own active goals. A new goal's name comes from what the
user typed in chat, and is checked by the redaction scanner like chat text."""

import json
import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.banking.models import Account
from apps.budgets import funds as budget_funds
from apps.budgets import services as budget_services
from apps.budgets.models import Budget, FundFrequency, FundKind, SinkingFund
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
from apps.planning.plan import compare
from apps.planning.schedule import Frequency
from apps.transactions.models import Category, CategoryKind

from . import scanner
from .models import AIProposal, ProposalBundle, ProposalStatus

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
    "description": 'CAD, digits with up to 2 decimals: "795.00".',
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
    """$1,234.50, or -$1,234.50 (Decimal, never through float)."""
    amount = amount.quantize(Decimal("0.01"))
    return f"-${-amount:,}" if amount < 0 else f"${amount:,}"


def signed(amount):
    """+$1,234.50 or -$1,234.50; $0.00 for no change."""
    return f"+{cad(amount)}" if amount > 0 else cad(amount)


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
    # Field name -> "money" | "date" | "category" | "account" | "goal" | "text" | "bool", for
    # storing values (a category, account or goal by its id).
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

    def model_summary(self, obj):
        """The summary as the model is told it (without anything it mustn't see)."""
        return self.summary(obj)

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
            elif kind in ("category", "account", "goal"):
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
            elif kind == "account":
                account = Account.objects.for_user(user).filter(pk=value).first()
                if account is None:
                    raise ProposalError("Its linked account no longer exists.")
                values[name] = account
            elif kind == "goal":
                goal = (
                    SinkingFund.objects.for_user(user)
                    .filter(pk=value, kind=FundKind.GOAL, archived=False)
                    .select_related("account")
                    .first()
                )
                if goal is None:
                    raise ProposalError("The goal no longer exists or is archived.")
                values[name] = goal
            else:
                values[name] = value
        return values


class AddIncomePeriod(Kind):
    name = "add_income_period"
    label = "Add income"
    description = (
        "Propose adding pay the user told you about (a job, co-op term, side work or a "
        "one-off) to their plan. It's only a proposal: the user confirms it in the app. Use "
        "only what the user said; if the amount, gross or net (pre-tax is gross) or how often "
        "is missing, ask. Only months given (Jan-April): the 1st of the first to the last day "
        "of the last, their next time after today."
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
        "app. Use only what the user said; if the amount or how often is missing, ask. A cost "
        "with no dates that goes with another change (rent while on a co-op) uses its dates."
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
        "amount the user gave or agreed to (or a get_week_tightening cap they want kept)."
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


def _saved_money(value):
    """An amount already saved: like `_money`, but $0 is fine."""
    text = value.strip().removeprefix("$").replace(",", "").strip()
    if not AMOUNT.match(text):
        raise ProposalError(
            "Amounts are CAD as digits with up to 2 decimals, like 795.00. Ask the user for "
            "the amount if they didn't give one."
        )
    return Decimal(text).quantize(Decimal("0.01"))


def _goal_name(value):
    """A goal's name from the chat: what the user typed, so the scanner checks it like chat
    text (and the model's validator refuses account numbers)."""
    name = value.strip()
    found = sorted({finding.kind for finding in scanner.scan_text(name)})
    if found:
        what = ", ".join(scanner.LABELS[kind] for kind in found)
        raise ProposalError(
            f"The goal's name looks like it holds a {what}. Use a short name without it, or "
            "ask the user what to call the goal."
        )
    return name


def _goal_rows(status, saved=True):
    """What a goal needs, as preview rows: saved so far (unless shown already), left, per
    month and per week."""
    rows = [["Saved so far", cad(status.saved)]] if saved else []
    rows.append(["Left to save", cad(status.remaining)])
    if status.overdue:
        return rows
    months, weeks = status.months_left, status.weeks_left
    rows.append(
        ["Per month", f"{cad(status.per_month)} ({months} month{'s' * (months != 1)} left)"]
    )
    rows.append(["Per week", f"{cad(status.per_week)} ({weeks} week{'s' * (weeks != 1)} left)"])
    return rows


GOAL_NOTE = (
    "Per month and per week are worked out by the app: what's left to save over the months "
    "(weeks) to the target date, this one included. Goals are a line of their own in the "
    "monthly plan, and what's still needed this month comes off safe to spend today."
)


def _goal_status(user, goal, changed=True):
    """The goal's status today, as if `goal` (unsaved or edited) were saved when `changed`."""
    book = budget_funds.Book(user, timezone.localdate(), (goal,) if changed else ())
    return book.status_of(goal)


class AddGoal(Kind):
    name = "add_goal"
    label = "Add a goal"
    description = (
        'Propose a savings goal the user told you about ("$10k by August", an emergency '
        "fund). It's only a proposal: the user confirms it in the app, where they can link an "
        "account. Use only what the user said; if the amount or date is missing, ask. A month "
        "without a day is its last day."
    )
    properties = {
        "name": {**LABEL, "description": 'What the goal is for, in the user\'s words, e.g. "Car".'},
        "target_amount": {**MONEY, "description": f"The goal. {MONEY['description']}"},
        "target_date": {**DATE, "description": "When it's wanted by (YYYY-MM-DD)."},
        "start_date": {
            **DATE,
            "description": "Optional. When saving starts (YYYY-MM-DD, default today).",
        },
        "starting_amount": {
            **MONEY,
            "description": "Optional. What the user has already saved toward it (CAD).",
        },
    }
    required = ("name", "target_amount", "target_date")
    fields = {
        "name": "text",
        "target_amount": "money",
        "target_date": "date",
        "start_date": "date",
        "starting_amount": "money",
        "account": "account",
    }

    def parse(self, user, arguments):
        values = {
            "name": _goal_name(arguments["name"]),
            "target_amount": _money(arguments["target_amount"]),
            "target_date": _date(arguments["target_date"], "target_date"),
            "start_date": (
                _date(arguments["start_date"], "start_date")
                if arguments.get("start_date")
                else None
            ),
            "starting_amount": (
                _saved_money(arguments["starting_amount"])
                if arguments.get("starting_amount")
                else None
            ),
        }
        return values

    def _fields(self, values):
        return {k: v for k, v in values.items() if v is not None}

    def build(self, user, values):
        return SinkingFund(
            user=user, kind=FundKind.GOAL, frequency=FundFrequency.ONCE, **self._fields(values)
        )

    def summary(self, obj):
        return f"Add the goal “{obj.name}”: {cad(obj.target_amount)} by {_day(obj.target_date)}"

    def preview(self, obj):
        status = _goal_status(obj.user, obj)
        rows = [
            ["Goal", obj.name],
            ["Target", cad(obj.target_amount)],
            ["Target date", _day(obj.target_date)],
            ["Saving from", _day(obj.start_date)],
        ]
        if obj.account_id:
            rows.append(["Saved so far follows", "your linked account's balance"])
        else:
            rows.append(["Already saved", cad(obj.starting_amount)])
        rows += _goal_rows(status, saved=bool(obj.account_id))
        notes = [GOAL_NOTE]
        if status.unknown:
            notes.append("The linked account has no balance yet, so it counts $0 saved.")
        if status.shared_with:
            notes.append(
                "Its linked account is shared with other funds or goals: its balance goes to "
                "whichever is needed soonest first, so nothing counts twice."
            )
        return {"rows": rows, "months": [], "notes": notes}

    def apply(self, actor, user, values):
        fund = budget_services.create_fund(
            actor, kind=FundKind.GOAL, frequency=FundFrequency.ONCE, **self._fields(values)
        )
        return [("create", fund)]

    def form(self, user, obj, data=None):
        from apps.budgets.forms import GoalForm

        return GoalForm(data, instance=obj, user=user)


class UpdateGoal(Kind):
    name = "update_goal"
    label = "Change a goal"
    description = (
        "Propose a new target amount and/or target date for one of the user's savings goals, "
        "named by its goal_ref from get_goals_and_funds (call it first). It's only a "
        "proposal: the user confirms it in the app. Use only what the user said."
    )
    properties = {
        "goal_ref": {
            "type": "string",
            "maxLength": 20,
            "description": 'The goal\'s goal_ref from get_goals_and_funds, e.g. "goal-abcdefgh".',
        },
        "target_amount": {
            **MONEY,
            "description": f"Optional. The new target. {MONEY['description']}",
        },
        "target_date": {**DATE, "description": "Optional. The new target date (YYYY-MM-DD)."},
    }
    required = ("goal_ref",)
    fields = {"goal": "goal", "target_amount": "money", "target_date": "date"}

    def parse(self, user, arguments):
        goal = budget_funds.find_goal(user, arguments["goal_ref"])
        if goal is None:
            raise ProposalError(
                "There's no goal with that goal_ref. Call get_goals_and_funds for the goals' "
                "refs, or ask the user which goal they mean."
            )
        values = {
            "goal": goal,
            "target_amount": (
                _money(arguments["target_amount"]) if arguments.get("target_amount") else None
            ),
            "target_date": (
                _date(arguments["target_date"], "target_date")
                if arguments.get("target_date")
                else None
            ),
        }
        if values["target_amount"] is None and values["target_date"] is None:
            raise ProposalError("Give a new target_amount, a new target_date or both.")
        return values

    def build(self, user, values):
        goal = values["goal"]
        goal.current = (goal.target_amount, goal.target_date)
        for name in ("target_amount", "target_date"):
            if values.get(name) is not None:
                setattr(goal, name, values[name])
        return goal

    def _change(self, obj):
        amount, day = obj.current
        parts = []
        if obj.target_amount != amount:
            parts.append(f"target {cad(obj.target_amount)} (was {cad(amount)})")
        if obj.target_date != day:
            parts.append(f"target date {_day(obj.target_date)} (was {_day(day)})")
        return " and ".join(parts) or "no change"

    def summary(self, obj):
        return f"Change the goal “{obj.name}”: {self._change(obj)}"

    def model_summary(self, obj):
        return f"Change goal {budget_funds.goal_ref(obj)}: {self._change(obj)}"

    def preview(self, obj):
        amount, day = obj.current
        before = budget_funds.Book(obj.user, timezone.localdate()).status_of(obj)
        after = _goal_status(obj.user, obj)
        rows = [
            ["Target", f"{cad(obj.target_amount)} (now {cad(amount)})"],
            ["Target date", f"{_day(obj.target_date)} (now {_day(day)})"],
        ]
        rows += _goal_rows(after)
        if not before.overdue:
            rows.append(["Now", f"{cad(before.per_month)} a month, {cad(before.per_week)} a week"])
        return {"rows": rows, "months": [], "notes": [GOAL_NOTE]}

    def apply(self, actor, user, values):
        fields = {k: v for k, v in values.items() if k in ("target_amount", "target_date") and v}
        return [("update", budget_services.update_fund(actor, values["goal"], **fields))]

    def form(self, user, obj, data=None):
        from .forms import GoalChangeForm

        return GoalChangeForm(data, instance=obj, user=user)


KINDS = {
    kind.name: kind
    for kind in (
        AddIncomePeriod(),
        AddRecurringExpense(),
        SetCategoryBudget(),
        AddGoal(),
        UpdateGoal(),
    )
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
    obj: object = None  # the unsaved object it describes
    model_summary: str = ""  # the summary as the model is told it (no goal names)

    def tool_result(self):
        """What the model is told: the proposal waits for the user, with its preview."""
        return {
            "status": "Proposed. Nothing has changed yet: the user confirms, tweaks or "
            "rejects it in the app.",
            "summary": self.model_summary or self.summary,
            "preview": {"rows": self.preview["rows"], "notes": self.preview["notes"]},
        }


def dump_draft(found):
    """A Draft as JSON-ready data, kept with a chat turn that waits between requests."""
    return {
        "tool": found.kind.name,
        "values": found.kind.dump(found.values),
        "summary": found.summary,
        "preview": found.preview,
    }


def load_draft(user, data):
    """The Draft `dump_draft` kept, checked again against today's data; None when it no
    longer holds (its category was deleted since, say), so it's left out of the bundle."""
    kind = KINDS.get(data.get("tool"))
    if kind is None:
        return None
    try:
        values = kind.load(user, data["values"])
        obj = kind.check(user, values)
    except ProposalError:
        return None
    return Draft(kind, values, data["summary"], data["preview"], obj, kind.model_summary(obj))


def _on_year(day, year):
    """`day` in `year` (Feb 29 becomes Feb 28)."""
    try:
        return day.replace(year=year)
    except ValueError:
        return day.replace(year=year, day=28)


def _last_payment(obj):
    if obj.frequency == Frequency.ONCE:
        return obj.start_date
    return obj.end_date


def draft(user, name, arguments, earlier=(), today=None):
    """A Draft for one propose call, or ProposalError saying what's wrong. `earlier` holds the
    turn's drafts so far (one bundle): a second budget for the same category is refused. With
    `today` (a chat turn), income or an expense that's over before today is refused too: it's
    almost always the wrong year."""
    kind = KINDS.get(name)
    if kind is None:
        raise ProposalError("Unknown tool.")
    values = kind.parse(user, arguments)
    target = values.get("target_date") if isinstance(kind, AddGoal | UpdateGoal) else None
    if today is not None and target is not None and target < today:
        moved = _on_year(target, today.year)
        if moved < today:
            moved = _on_year(target, today.year + 1)
        raise ProposalError(
            f"That target date is over: today is {today.isoformat()}. The next time it comes "
            f"is {moved.isoformat()}: propose again with it, unless the user meant otherwise."
        )
    obj = kind.check(user, values)
    if today is not None and isinstance(obj, IncomePeriod | RecurringExpense):
        last = _last_payment(obj)
        if last is not None and last < today:
            years = today.year - last.year + (_on_year(last, today.year) < today)
            start, end = _on_year(obj.start_date, obj.start_date.year + years), None
            if obj.end_date:
                end = _on_year(obj.end_date, obj.end_date.year + years)
            moved = start.isoformat() + (f" to {end.isoformat()}" if end else "")
            raise ProposalError(
                f"Those dates are over: today is {today.isoformat()}. The next time they come "
                f"is {moved}: propose again with those dates, unless the user meant otherwise."
            )
    if isinstance(obj, Budget) and any(
        isinstance(d.obj, Budget) and d.obj.category_id == obj.category_id for d in earlier
    ):
        raise ProposalError(
            f"You already proposed a {obj.category.name} budget in this answer. Propose each "
            "budget once."
        )
    if (
        isinstance(obj, SinkingFund)
        and obj.pk
        and any(isinstance(d.obj, SinkingFund) and d.obj.pk == obj.pk for d in earlier)
    ):
        raise ProposalError(
            "You already proposed a change to this goal in this answer. Propose each goal's "
            "change once, with both the amount and the date if both change."
        )
    return Draft(kind, values, kind.summary(obj), kind.preview(obj), obj, kind.model_summary(obj))


# --- The bundle's effect on projected monthly savings ---

EFFECT_NOTE = (
    "Projected savings is what the monthly plan leaves over each month: income after "
    "estimated tax, CPP and EI, less recurring expenses, budgets, sinking funds and goals."
)


def effect(user, objects, today=None):
    """What confirming `objects` (unsaved, validated) would do to the monthly plan's projected
    left over, month by month and on average, as preview rows; None when there's nothing."""
    if not objects:
        return None
    result = compare(user, objects, today or timezone.localdate())
    months = result.months
    window = f"{months[0].span.start:%b %Y} to {months[-1].span.start:%b %Y}"
    rows = [
        [
            "Projected savings a month",
            f"{cad(result.average_before)} now, {cad(result.average_after)} with "
            f"{'this change' if len(objects) == 1 else 'these changes'} (average, {window})",
        ],
        ["Change a month", signed(result.average_change)],
        [f"Change over {len(months)} months", signed(result.total_change)],
    ]
    notes = [EFFECT_NOTE]
    changed = result.changed
    if not changed:
        notes.insert(0, "This doesn't change projected savings in these months.")
    elif len(changed) < len(months):
        notes.append("Other months don't change.")
    return {
        "rows": rows,
        "months": [
            [f"{m.span.start:%b %Y}", cad(m.before), cad(m.after), signed(m.change)]
            for m in changed
        ],
        "notes": notes,
    }


def bundle_result(user, drafts, today=None):
    """The turn's bundle so far, for the model after each propose call: the summaries and the
    effect of confirming them all (without the page's explanatory notes)."""
    found = effect(user, [d.obj for d in drafts], today)
    if found:
        found = {"rows": found["rows"], "months_changed": found["months"]}
    return {
        "bundle": [d.model_summary or d.summary for d in drafts],
        "effect_on_projected_monthly_savings": found,
    }


def save(user, conversation, message, drafts, today=None):
    """Saves a turn's drafts as one bundle of pending proposals, with the bundle's effect
    (written by the system, not audited: they change nothing until confirmed)."""
    if not drafts:
        return []
    found = effect(user, [d.obj or d.kind.check(user, d.values) for d in drafts], today)
    bundle = ProposalBundle.objects.create(
        user=user,
        conversation=conversation,
        message=message,
        effect=json.dumps(found) if found else "",
    )
    return [
        AIProposal.objects.create(
            user=user,
            bundle=bundle,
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


def _apply(user, locked):
    """Applies one locked pending proposal as the AI and records the user's confirmation;
    returns the object it describes (as checked just before)."""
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
    return obj


def confirm(user, proposal):
    """Applies the proposal through the services in one transaction, as the AI (each write's
    AuditEvent links the proposal), and records the user's confirmation. Raises
    ValidationError (nothing changed) when it can't be applied."""
    expire_stale(user)
    try:
        with transaction.atomic():
            locked = _decide(proposal, user)
            _apply(user, locked)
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
    proposal.reviewed = None
    proposal.shown_summary = proposal.summary
    proposal.shown_preview = proposal.preview_data
    if proposal.status == ProposalStatus.PENDING:
        try:
            proposal.reviewed, proposal.shown_summary, proposal.shown_preview = review(proposal)
        except ProposalError as error:
            proposal.problem = error.message
    return proposal


# --- Bundles ---


def _pending_in(bundle, user):
    """The bundle's pending proposals, locked, oldest first; ValidationError when none."""
    if bundle.user_id != user.pk:
        raise ValidationError("This proposal isn't yours.")
    pending = list(
        AIProposal.objects.select_for_update()
        .filter(bundle=bundle, user=user, status=ProposalStatus.PENDING)
        .order_by("created_at")
    )
    if not pending:
        raise ValidationError("Nothing in this bundle is waiting for you.")
    return pending


def confirm_bundle(user, bundle):
    """Applies every pending proposal in the bundle in one transaction (all or none), as
    `confirm` does each, and stores the bundle's effect as confirmed. Returns the confirmed
    proposals; raises ValidationError naming the one that can't be applied."""
    expire_stale(user)
    with transaction.atomic():
        pending = _pending_in(bundle, user)
        objects = []
        for locked in pending:
            try:
                kind = kind_of(locked)
                objects.append(kind.check(user, kind.load(user, locked.args_data)))
            except ProposalError as error:
                raise ValidationError(f"“{locked.summary}”: {error.message}") from None
        found = effect(user, objects)
        for locked in pending:
            try:
                _apply(user, locked)
            except ProposalError as error:
                raise ValidationError(f"“{locked.summary}”: {error.message}") from None
            except ValidationError as error:
                raise ValidationError(f"“{locked.summary}”: {_errors(error)}") from None
        ProposalBundle.objects.filter(pk=bundle.pk).update(
            effect=json.dumps(found) if found else ""
        )
    return pending


def reject_bundle(user, bundle):
    """Rejects every pending proposal in the bundle (audited user updates)."""
    with transaction.atomic():
        pending = _pending_in(bundle, user)
        for locked in pending:
            core_services.update(
                Actor.for_user(user),
                locked,
                status=ProposalStatus.REJECTED,
                decided_at=timezone.now(),
            )
    return pending


def present_bundle(bundle, today=None):
    """Sets what a page shows for the bundle: each proposal `present`ed (`shown`), `pending`
    (how many wait), `problems` (pending ones that can't be applied as they are) and
    `shown_effect`: while any wait, the effect of confirming the ones that can be applied,
    from today's data; once none wait, the effect stored when it was saved or confirmed."""
    bundle.shown = [present(p) for p in bundle.proposals.all()]
    waiting = [p for p in bundle.shown if p.status == ProposalStatus.PENDING]
    bundle.pending = len(waiting)
    bundle.problems = sum(1 for p in waiting if p.problem)
    bundle.effect_is_live = bool(waiting)
    if waiting:
        objects = [p.reviewed for p in waiting if not p.problem]
        bundle.shown_effect = effect(bundle.user, objects, today)
    else:
        bundle.shown_effect = bundle.effect_data
    return bundle
