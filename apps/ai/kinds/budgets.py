"""Proposal kinds for budgets."""

from django.utils import timezone

from apps.budgets import services as budget_services
from apps.budgets.models import Budget
from apps.budgets.periods import Period
from apps.planning.budget_savings import budget_savings

from .base import (
    DATE,
    MONEY,
    Kind,
    ProposalError,
    cad,
    day_text,
    expense_category,
    parse_date,
    parse_money,
)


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
    writes = (Budget,)
    key_rows = ("Now", "Saves")
    about = ("category",)

    def parse(self, user, arguments):
        values = {
            "category": expense_category(user, arguments["category"]),
            "amount": parse_money(arguments["amount"]),
            "period": arguments["period"],
        }
        if arguments.get("start_date"):
            values["start_date"] = parse_date(arguments["start_date"], "start_date")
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

    def check_draft(self, obj, earlier, today):
        if any(isinstance(d.obj, Budget) and d.obj.category_id == obj.category_id for d in earlier):
            raise ProposalError(
                f"You already proposed a {obj.category.name} budget in this answer. Propose "
                "each budget once."
            )

    def summary(self, obj):
        per = obj.get_period_display().lower()
        return f"Set the {obj.category.name} budget to {cad(obj.amount)} {per}"

    def preview(self, obj):
        return self.preview_on(obj)

    def preview_on(self, obj, today=None):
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
        rows.append(["Starts", day_text(obj.start_date)])
        found = budget_savings(
            obj.user, obj.category, obj.amount, obj.period, today or timezone.localdate()
        )
        saves_rows, saves_notes = savings_preview(obj, found)
        return {"rows": rows + saves_rows, "months": [], "notes": notes + saves_notes}

    def apply(self, actor, user, values):
        budget = self.existing(user, values["category"])
        if budget is None:
            fields = {k: v for k, v in values.items() if v is not None}
            return [("create", budget_services.create_budget(actor, **fields))]
        fields = {k: v for k, v in values.items() if k != "category" and v is not None}
        return [("update", budget_services.update_budget(actor, budget, **fields))]

    def form(self, user, obj, data=None):
        from ..forms import BudgetProposalForm

        return BudgetProposalForm(data, instance=obj, user=user)


def _window(spans):
    first, last = spans[0].start, spans[-1].start
    if first == last:
        return f"{first:%b %Y}"
    return (
        f"{first:%b} to {last:%b %Y}"
        if first.year == last.year
        else f"{first:%b %Y} to {last:%b %Y}"
    )


def savings_preview(obj, found):
    """(rows, notes) saying what the budget saves against recent spending (`found`, a
    BudgetSavings): the card and the model's tool result both get them."""
    if found.average is None:
        return [["Recent spending", "No full month of spending yet"]], []
    left_out = ", one-offs left out" if found.one_offs else ""
    rows = [
        [
            "Recent spending",
            f"{cad(found.average)} a month (average, {_window(found.spans)}{left_out})",
        ]
    ]
    saved = found.per_month
    if saved > 0:
        rows.append(["Saves", f"{cad(saved)} a month, {cad(found.per_year)} a year"])
    elif saved == 0:
        rows.append(["Saves", "Nothing: the budget matches recent spending"])
    else:
        rows.append(
            ["Saves", f"Nothing: it's {cad(-saved)} a month more than you've been spending"]
        )
    notes = []
    if obj.period != Period.MONTHLY:
        per = obj.get_period_display().lower()
        notes.append(f"{cad(obj.amount)} {per} is {cad(found.budget)} in an average month.")
    if found.one_offs:
        notes.append(
            f"The average leaves out {cad(found.one_offs.amount)} of one-off "
            f"{obj.category.name} spending ({found.one_offs.unnamed})."
        )
    notes.append(
        "Saves compares the budget with recent spending; the effect on projected savings "
        "compares it with the monthly plan."
    )
    return rows, notes
