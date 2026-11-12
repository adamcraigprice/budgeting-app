"""Proposal kinds for the monthly plan: income periods and recurring expenses."""

from apps.budgets.models import Budget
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

from .base import (
    DATE,
    FREQUENCY,
    LABEL,
    MONEY,
    Kind,
    ProposalError,
    cad,
    expense_category,
    on_year,
    optional,
    parse_date,
    parse_money,
    schedule,
)


def _last_payment(obj):
    if obj.frequency == Frequency.ONCE:
        return obj.start_date
    return obj.end_date


class DatedKind(Kind):
    """A kind whose object is paid on dates (income or an expense)."""

    def check_draft(self, obj, earlier, today):
        """On a chat turn, refuses one whose last payment is already over (almost always the
        wrong year), naming the same dates a year on."""
        if today is None:
            return
        last = _last_payment(obj)
        if last is None or last >= today:
            return
        years = today.year - last.year + (on_year(last, today.year) < today)
        start, end = on_year(obj.start_date, obj.start_date.year + years), None
        if obj.end_date:
            end = on_year(obj.end_date, obj.end_date.year + years)
        moved = start.isoformat() + (f" to {end.isoformat()}" if end else "")
        raise ProposalError(
            f"Those dates are over: today is {today.isoformat()}. The next time they come "
            f"is {moved}: propose again with those dates, unless the user meant otherwise."
        )


class AddIncomePeriod(DatedKind):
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
    writes = (IncomePeriod,)

    def parse(self, user, arguments):
        return {
            "label": arguments["label"].strip(),
            "kind": arguments["kind"],
            "amount": parse_money(arguments["amount"]),
            "basis": arguments["basis"],
            "frequency": arguments["frequency"],
            "start_date": parse_date(arguments["start_date"], "start_date"),
            "end_date": optional(arguments, "end_date", parse_date, "end_date"),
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
        data = schedule(obj)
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


class AddRecurringExpense(DatedKind):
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
    writes = (RecurringExpense,)

    def parse(self, user, arguments):
        category = arguments.get("category", "").strip()
        return {
            "label": arguments["label"].strip(),
            "amount": parse_money(arguments["amount"]),
            "frequency": arguments["frequency"],
            "start_date": parse_date(arguments["start_date"], "start_date"),
            "end_date": optional(arguments, "end_date", parse_date, "end_date"),
            "category": expense_category(user, category) if category else None,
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
        data = schedule(obj)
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
