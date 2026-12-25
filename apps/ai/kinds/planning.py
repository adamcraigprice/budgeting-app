"""Proposal kinds for the monthly plan: adding, changing and ending income periods and
recurring expenses, and adding a recurring charge the app detected. A change names its item by
the ref get_plan_items hands out (a detected charge, get_subscriptions'), resolved only among
the user's own rows."""

from datetime import timedelta

from django.core.exceptions import ValidationError

from apps.budgets.models import Budget
from apps.planning import recurring as planning_recurring
from apps.planning import services as planning_services
from apps.planning.models import (
    Basis,
    ExpenseSource,
    IncomeKind,
    IncomePeriod,
    IncomeSource,
    RecurringExpense,
)
from apps.planning.schedule import Frequency, dates_between

from .. import refs
from .base import (
    DATE,
    FREQUENCY,
    LABEL,
    MONEY,
    Kind,
    ProposalError,
    cad,
    day_text,
    draft_day,
    errors_text,
    expense_category,
    on_year,
    optional,
    parse_date,
    parse_money,
    ref_property,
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
    key_rows = ("First payment",)
    leads_with_plan = True
    about = ("label",)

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
    key_rows = ("First payment",)
    leads_with_plan = True
    about = ("label",)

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


# --- Changing and ending what's in the plan (named by a ref from get_plan_items) ---

PLAN_REF_ERROR = (
    "There's no income or recurring expense with that ref. Call get_plan_items for the refs, or "
    "ask the user which one they mean."
)
# Fields `update_plan_item` may change, and those a split's new item copies from the old one.
CHANGES = ("amount", "frequency", "basis", "category", "start_date")
COPIED = {
    IncomePeriod: ("label", "kind", "amount", "basis", "frequency", "end_date", "term"),
    RecurringExpense: (
        "label",
        "amount",
        "frequency",
        "end_date",
        "category",
        "merchant",
        "is_subscription",
        "term",
    ),
}
# How far ahead a split looks for the item's next payment on or after its from_date.
NEXT_PAYMENT_DAYS = 400


def _plan_item(user, arguments):
    found = refs.find(user, "income", arguments.get("ref")) or refs.find(
        user, "expense", arguments.get("ref")
    )
    if found is None:
        raise ProposalError(PLAN_REF_ERROR)
    income = isinstance(found, IncomePeriod)
    return {"income": found if income else None, "expense": None if income else found}


def _item(values):
    return values["income"] or values["expense"]


def _fresh(values):
    """The item as stored, to edit: `build` runs more than once on the same values (draft,
    check, apply), so it never edits the values' own object."""
    item = _item(values)
    return type(item).objects.select_related("term").get(pk=item.pk)


def _next_part(item):
    """What `item` goes on as: a change from a date ends it and adds a copy from the next day."""
    if item.end_date is None:
        return None
    after = (
        type(item)
        .objects.select_related("term")
        .filter(user=item.user, start_date=item.end_date + timedelta(days=1))
    )
    # Labels are encrypted, so they're compared here.
    return next((part for part in after if part.label == item.label), None)


def _part_on(item, day):
    """The part of `item` that's paid on `day`: another change may have split it since this one
    was proposed ("$900 from January", confirmed, then "$950 from July")."""
    while day and item.end_date and item.end_date < day:
        after = _next_part(item)
        if after is None:
            break
        item = after
    return item


def _parts_changed_along(item, changes):
    """The later parts of `item` a change without a date is about too, with it made: those that
    still had the same. Rent's new category goes for the part from January as well, a new amount
    only when that part had the old one."""
    parts, part = [], item
    while part := _next_part(part):
        part.changes = {
            name: value
            for name, value in changes.items()
            if name != "start_date" and getattr(part, name) == item.current[name]
        }
        for name, value in part.changes.items():
            setattr(part, name, value)
        if part.changes:
            parts.append(part)
    return parts


def _what(item):
    return "income" if isinstance(item, IncomePeriod) else "the expense"


def _same_item(obj, earlier):
    """Refuses a second change to the same item in one answer."""
    if any(type(d.obj) is type(obj) and d.obj.pk == obj.pk for d in earlier):
        raise ProposalError(
            "You already proposed a change to this item in this answer. Propose each item's "
            "change once, with everything that changes."
        )


def _update(item):
    if isinstance(item, IncomePeriod):
        return planning_services.update_income
    return planning_services.update_expense


class UpdatePlanItem(DatedKind):
    name = "update_plan_item"
    label = "Change income or an expense"
    description = (
        "Propose a change to one income or recurring expense, named by its ref from "
        "get_plan_items (call it first). It's only a proposal: the user confirms it in the app. "
        "Use only what the user said. A change from a date (a raise, rent going up in January) "
        "gives from_date: the item then ends the day before and goes on with the change."
    )
    properties = {
        "ref": ref_property("get_plan_items"),
        "amount": {**MONEY, "description": "Optional. The new amount each payment (CAD text)."},
        "frequency": {"type": "string", "enum": list(Frequency.values)},
        "basis": {"type": "string", "enum": list(Basis.values), "description": "Income only."},
        "category": {
            "type": "string",
            "maxLength": 60,
            "description": "Expenses only. One of the user's expense category names.",
        },
        "start_date": {**DATE, "description": "Optional. A new first payment date."},
        "from_date": {**DATE, "description": "Optional. When the change takes effect."},
    }
    required = ("ref",)
    fields = {
        "income": "income",
        "expense": "expense",
        "amount": "money",
        "frequency": "text",
        "basis": "text",
        "category": "category",
        "start_date": "date",
        "from_date": "date",
    }
    writes = (IncomePeriod, RecurringExpense)
    key_rows = ()
    leads_with_plan = True
    about = ("income", "expense")
    changes = CHANGES
    starts = "from_date"

    def parse(self, user, arguments):
        values = _plan_item(user, arguments)
        category = (arguments.get("category") or "").strip()
        values.update(
            {
                "amount": optional(arguments, "amount", parse_money),
                "frequency": arguments.get("frequency") or None,
                "basis": arguments.get("basis") or None,
                "category": expense_category(user, category) if category else None,
                "start_date": optional(arguments, "start_date", parse_date, "start_date"),
                "from_date": optional(arguments, "from_date", parse_date, "from_date"),
            }
        )
        if values["income"] and values["category"]:
            raise ProposalError("category is for expenses only; income has none.")
        if values["expense"] and values["basis"]:
            raise ProposalError("basis (gross or net) is for income only.")
        if not any(values[name] for name in CHANGES):
            raise ProposalError(
                "Give what changes: amount, frequency, basis, category or start_date. To end "
                "it, use end_plan_item."
            )
        if values["start_date"] and values["from_date"]:
            raise ProposalError("Give from_date or start_date, not both.")
        return values

    def build(self, user, values):
        start = values.get("from_date")
        item = _part_on(_fresh(values), start)
        item.current = {name: getattr(item, name, None) for name in (*CHANGES, "end_date")}
        item.proposed = values
        changes = {name: values[name] for name in CHANGES if values.get(name) is not None}
        item.split = None
        if start is None or start <= item.start_date:
            for name, value in changes.items():
                setattr(item, name, value)
            item.later_parts = _parts_changed_along(item, changes)
            item.plan_changes = [item, *item.later_parts]
            return item
        if item.frequency == Frequency.ONCE:
            raise ProposalError("A one-off can't change from a date: give no from_date.")
        if "frequency" in changes:
            first = start
        else:
            later = item.payment_dates(start, start + timedelta(days=NEXT_PAYMENT_DAYS))
            if not later:
                raise ProposalError(
                    "It has no payments left on or after from_date, so there's nothing to change."
                )
            first = later[0]
        model = type(item)
        split = model(user=item.user, **{name: getattr(item, name) for name in COPIED[model]})
        split.source = IncomeSource.AI if model is IncomePeriod else ExpenseSource.AI
        for name, value in changes.items():
            setattr(split, name, value)
        split.start_date = first
        item.end_date = first - timedelta(days=1)
        item.split = split
        item.plan_changes = [item, split]
        return item

    def check(self, user, values):
        obj = super().check(user, values)
        if obj.split is not None:
            try:
                obj.split.full_clean()
            except ValidationError as error:
                raise ProposalError(errors_text(error)) from None
        return obj

    def check_draft(self, obj, earlier, today):
        _same_item(obj, earlier)
        if today is not None and obj.split is not None:
            super().check_draft(obj.split, earlier, today)

    def _change(self, obj):
        after = obj.split or obj
        before = obj.current
        parts = []
        if after.amount != before["amount"]:
            parts.append(f"{cad(after.amount)} each payment (was {cad(before['amount'])})")
        if after.frequency != before["frequency"]:
            parts.append(
                f"paid {after.get_frequency_display().lower()} "
                f"(was {Frequency(before['frequency']).label.lower()})"
            )
        if isinstance(obj, IncomePeriod) and after.basis != before["basis"]:
            parts.append(f"{after.basis} (was {before['basis']})")
        if isinstance(obj, RecurringExpense) and after.category != before["category"]:
            was = before["category"].name if before["category"] else "none"
            now = after.category.name if after.category else "none"
            parts.append(f"category {now} (was {was})")
        if obj.split is None and after.start_date != before["start_date"]:
            parts.append(
                f"first payment {day_text(after.start_date)} (was {day_text(before['start_date'])})"
            )
        text = " and ".join(parts) or "no change"
        if obj.split is not None:
            text += f", from {day_text(obj.split.start_date)}"
        return text

    def summary(self, obj):
        return f"Change {_what(obj)} “{obj.label}”: {self._change(obj)}"

    def model_summary(self, obj):
        return f"Change {refs.ref(obj)}: {self._change(obj)}"

    def preview(self, obj):
        before = obj.current
        if obj.split is None:
            data = schedule(obj)
        else:
            data = schedule(obj.split)
            data["rows"].insert(
                0,
                [
                    "Until then",
                    f"{cad(before['amount'])} "
                    f"{Frequency(before['frequency']).label.lower()} to {day_text(obj.end_date)}",
                ],
            )
            data["notes"].append(
                "It ends the day before the change and a copy with the change starts then, so "
                "earlier months keep what they were."
            )
        data["rows"].insert(0, ["Changes", self._change(obj)])
        if obj.split is None:
            data["notes"].extend(
                f"The part from {day_text(part.start_date)} changes too."
                for part in obj.later_parts
            )
        if getattr(obj.split or obj, "basis", None) == Basis.GROSS:
            data["notes"].append(
                "Gross pay: the monthly plan counts it after estimated tax, CPP and EI."
            )
        return data

    def apply(self, actor, user, values):
        obj = self.build(user, values)
        update = _update(obj)
        if obj.split is None:
            changes = {name: getattr(obj, name) for name in CHANGES if values.get(name)}
            return [
                ("update", update(actor, obj, **changes)),
                *(("update", update(actor, p, **p.changes)) for p in obj.later_parts),
            ]
        split = obj.split
        fields = {name: getattr(split, name) for name in COPIED[type(split)]}
        fields.update(start_date=split.start_date, source=split.source)
        if isinstance(split, IncomePeriod):
            created = planning_services.create_income(actor, **fields)
        else:
            created = planning_services.create_expense(actor, **fields)
        return [("update", update(actor, obj, end_date=obj.end_date)), ("create", created)]

    def form(self, user, obj, data=None):
        from ..forms import PlanItemChangeForm

        return PlanItemChangeForm(
            data, user=user, income=isinstance(obj, IncomePeriod), initial=obj.proposed
        )


class EndPlanItem(Kind):
    name = "end_plan_item"
    label = "End income or an expense"
    description = (
        "Propose an end date for one income or recurring expense (a job ending, a lease or "
        "plan cancelled), named by its ref from get_plan_items (call it first). It's only a "
        "proposal: the user confirms it in the app."
    )
    properties = {
        "ref": ref_property("get_plan_items"),
        "end_date": {**DATE, "description": "The last day it's paid or worked (YYYY-MM-DD)."},
    }
    required = ("ref", "end_date")
    fields = {"income": "income", "expense": "expense", "end_date": "date"}
    writes = (IncomePeriod, RecurringExpense)
    key_rows = ("No longer planned",)
    about = ("income", "expense")

    def parse(self, user, arguments):
        values = _plan_item(user, arguments)
        item = _item(values)
        if item.frequency == Frequency.ONCE:
            raise ProposalError("That's a one-off: it has no end date.")
        values["end_date"] = parse_date(arguments["end_date"], "end_date")
        if item.end_date == values["end_date"]:
            raise ProposalError("It already ends on that date.")
        return values

    def build(self, user, values):
        item = _fresh(values)
        item.current = item.end_date
        item.end_date = values["end_date"]
        return item

    def check_draft(self, obj, earlier, today):
        _same_item(obj, earlier)

    def _change(self, obj):
        was = day_text(obj.current) if obj.current else "no end date"
        return f"last day {day_text(obj.end_date)} (was {was})"

    def summary(self, obj):
        return f"End {_what(obj)} “{obj.label}”: {self._change(obj)}"

    def model_summary(self, obj):
        return f"End {refs.ref(obj)}: {self._change(obj)}"

    def preview(self, obj):
        rows = [
            ["Last day", day_text(obj.end_date)],
            ["Now", day_text(obj.current) if obj.current else "No end date"],
            ["Each payment", f"{cad(obj.amount)} {obj.get_frequency_display().lower()}"],
        ]
        after = obj.end_date + timedelta(days=1)
        year = on_year(after, after.year + 1) - timedelta(days=1)  # its last day: 12 months, not 13
        dropped = dates_between(obj.frequency, obj.start_date, obj.current, after, year)
        if dropped:
            plural = "s" * (len(dropped) != 1)
            rows.append(
                [
                    "No longer planned",
                    f"{len(dropped)} payment{plural}, {cad(obj.amount * len(dropped))}, in the "
                    "year after",
                ]
            )
        else:
            rows.append(["No longer planned", "Nothing in the year after"])
        notes = ["Payments up to the last day stay in the plan."]
        return {"rows": rows, "months": [], "notes": notes}

    def apply(self, actor, user, values):
        item = self.build(user, values)
        return [("update", _update(item)(actor, item, end_date=values["end_date"]))]

    def form(self, user, obj, data=None):
        from ..forms import EndDateForm

        return EndDateForm(data, user=user, initial={"end_date": obj.end_date})


# --- Confirming a detected recurring charge (a ref from get_subscriptions) ---


def _candidates(user):
    """The detected charges on offer on the draft's day (the turn's today, as
    get_subscriptions listed them)."""
    return planning_recurring.audit(user, draft_day()).candidates


class AddDetectedExpense(Kind):
    name = "add_detected_expense"
    label = "Add a detected recurring charge"
    description = (
        "Propose adding a recurring charge the app detected (get_subscriptions' detected list, "
        "by its ref) to the plan at its latest amount and frequency. It's only a proposal: the "
        "user confirms it in the app."
    )
    properties = {
        "ref": ref_property("get_subscriptions"),
        "is_subscription": {
            "type": "boolean",
            "description": "Optional. Whether it's a subscription (default: the app's guess).",
        },
    }
    required = ("ref",)
    fields = {"merchant_key": "text", "is_subscription": "bool"}
    writes = (RecurringExpense,)
    key_rows = ("From",)
    leads_with_plan = True
    about = ("merchant_key",)

    def parse(self, user, arguments):
        found = refs.find_detected(user, arguments.get("ref"), _candidates(user))
        if found is None:
            raise ProposalError(
                "There's no detected charge with that ref. Call get_subscriptions for the "
                "detected charges' refs, or ask the user which one they mean."
            )
        subscription = arguments.get("is_subscription")
        return {
            "merchant_key": found.merchant_key,
            "is_subscription": found.is_subscription if subscription is None else subscription,
        }

    def build(self, user, values):
        found = next(
            (c for c in _candidates(user) if c.merchant_key == values["merchant_key"]), None
        )
        if found is None:
            raise ProposalError("That detected charge isn't on offer any more.")
        expense = RecurringExpense(
            user=user,
            label=found.merchant_name,
            merchant=found.merchant_name,
            amount=found.amount,
            frequency=found.frequency,
            start_date=found.last_date,
            category=found.category,
            is_subscription=values["is_subscription"],
            source=ExpenseSource.DETECTED,
        )
        expense.candidate = found
        return expense

    def check_draft(self, obj, earlier, today):
        key = obj.candidate.merchant_key
        if any(
            getattr(d.obj, "candidate", None) and d.obj.candidate.merchant_key == key
            for d in earlier
        ):
            raise ProposalError("You already proposed adding this charge in this answer.")

    def _change(self, obj):
        return f"{cad(obj.amount)} {obj.get_frequency_display().lower()}"

    def summary(self, obj):
        return f"Add the detected charge “{obj.label}”: {self._change(obj)}"

    def model_summary(self, obj):
        ref = refs.detected_ref(obj.user, obj.candidate.merchant_key)
        return f"Add detected charge {ref}: {self._change(obj)}"

    def preview(self, obj):
        data = schedule(obj)
        found = obj.candidate
        data["rows"][2] = ["From", f"{day_text(obj.start_date)} (the latest charge)"]
        data["rows"].append(["Charges found", str(len(found.charges))])
        if obj.category_id:
            data["rows"].append(["Category", obj.category.name])
        data["rows"].append(["Subscription", "Yes" if obj.is_subscription else "No"])
        data["notes"].append(
            "From the latest charge's amount (in CAD) and date, with no end date, as Confirm "
            "on the Bills page adds it."
        )
        return data

    def apply(self, actor, user, values):
        found = self.build(user, values).candidate
        expense = planning_services.confirm_detected(
            actor, found, is_subscription=values["is_subscription"]
        )
        return [("create", expense)]

    def form(self, user, obj, data=None):
        from ..forms import DetectedChargeForm

        return DetectedChargeForm(data, user=user, initial={"is_subscription": obj.is_subscription})
