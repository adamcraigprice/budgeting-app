"""Proposal kinds for savings goals. The AI never sees a goal's name: `update_goal` names the
goal by the opaque `ref` the read tool `get_goals_and_funds` gives (`ai.refs`), resolved only
among the user's own active goals. A new goal's name comes from what the user typed in chat,
and is checked by the redaction scanner like chat text."""

from django.utils import timezone

from apps.budgets import funds as budget_funds
from apps.budgets import services as budget_services
from apps.budgets.models import FundFrequency, FundKind, SinkingFund

from .. import refs
from .base import (
    DATE,
    LABEL,
    MONEY,
    Kind,
    ProposalError,
    cad,
    day_text,
    on_year,
    optional,
    parse_date,
    parse_money,
    parse_saved_money,
    ref_property,
    typed_name,
)


def _goal_rows(status, saved=True):
    """What a goal needs, as preview rows: saved so far (unless shown already), left, per
    month and per week."""
    rows = [["Saved so far", cad(status.saved)]] if saved else []
    rows.append(["Left to save", cad(status.remaining)])
    if status.overdue:
        return rows
    months, weeks = status.months_left, status.weeks_left
    left = f"{months} month{'s' * (months != 1)} left"
    if status.first_month:
        left += f", {cad(status.first_month)} for {status.fund.start_date:%B}"
    rows.append(["Per month", f"{cad(status.per_month)} ({left})"])
    rows.append(["Per week", f"{cad(status.per_week)} ({weeks} week{'s' * (weeks != 1)} left)"])
    return rows


GOAL_NOTE = (
    "Per month and per week are worked out by the app: what's left to save over the months "
    "(weeks) to the target date, this one included; a goal that starts part-way through a month "
    "asks that month for its days left only. Goals are a line of their own in the "
    "monthly plan, and what's still needed this month comes off safe to spend today."
)


def _goal_status(user, goal, changed=True):
    """The goal's status today, as if `goal` (unsaved or edited) were saved when `changed`."""
    book = budget_funds.Book(user, timezone.localdate(), (goal,) if changed else ())
    return book.status_of(goal)


class GoalKind(Kind):
    """A kind that sets a goal's target date: on a chat turn, a date already over is refused
    with its next time."""

    def check_values(self, values, today):
        target = values.get("target_date")
        if target is None or target >= today:
            return
        moved = on_year(target, today.year)
        if moved < today:
            moved = on_year(target, today.year + 1)
        raise ProposalError(
            f"That target date is over: today is {today.isoformat()}. The next time it comes "
            f"is {moved.isoformat()}: propose again with it, unless the user meant otherwise."
        )


class AddGoal(GoalKind):
    name = "add_goal"
    label = "Add a goal"
    description = (
        'Propose a savings goal the user told you about ("$10k by August", an emergency '
        "fund). It's only a proposal: the user confirms it in the app. Use only what the user "
        "said; if the amount or date is missing, ask. A month without a day is its last day."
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
    writes = (SinkingFund,)
    key_rows = ("Per month",)
    about = ("name",)

    def parse(self, user, arguments):
        return {
            "name": typed_name(arguments["name"], "goal"),
            "target_amount": parse_money(arguments["target_amount"]),
            "target_date": parse_date(arguments["target_date"], "target_date"),
            "start_date": optional(arguments, "start_date", parse_date, "start_date"),
            "starting_amount": optional(arguments, "starting_amount", parse_saved_money),
        }

    def _fields(self, values):
        return {k: v for k, v in values.items() if v is not None}

    def build(self, user, values):
        return SinkingFund(
            user=user, kind=FundKind.GOAL, frequency=FundFrequency.ONCE, **self._fields(values)
        )

    def summary(self, obj):
        return f"Add the goal “{obj.name}”: {cad(obj.target_amount)} by {day_text(obj.target_date)}"

    def model_summary(self, obj):
        return f"Add a goal: {cad(obj.target_amount)} by {day_text(obj.target_date)}"

    def preview(self, obj):
        status = _goal_status(obj.user, obj)
        rows = [
            ["Goal", obj.name],
            ["Target", cad(obj.target_amount)],
            ["Target date", day_text(obj.target_date)],
            ["Saving from", day_text(obj.start_date)],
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


class UpdateGoal(GoalKind):
    """A goal's or a sinking fund's new target or date (one tool for both, to fit the prompt
    budget: the ref's prefix says which)."""

    name = "update_goal"
    label = "Change a goal or fund"
    description = (
        "Propose a new target amount and/or date for one of the user's savings goals or "
        "sinking funds, named by its ref from get_goals_and_funds (call it first). It's only "
        "a proposal: the user confirms it in the app. Use only what the user said."
    )
    properties = {
        "ref": ref_property("get_goals_and_funds"),
        "target_amount": {**MONEY, "description": f"Optional. {MONEY['description']}"},
        "target_date": {**DATE, "description": "Optional. The new date (YYYY-MM-DD)."},
    }
    required = ("ref",)
    fields = {"goal": "goal", "target_amount": "money", "target_date": "date"}
    writes = (SinkingFund,)
    key_rows = ("Per month", "Now")
    about = ("goal",)
    changes = ("target_amount", "target_date")

    def parse(self, user, arguments):
        goal = refs.find(user, "goal", arguments["ref"]) or refs.find(
            user, "fund", arguments["ref"]
        )
        if goal is None:
            raise ProposalError(
                "There's no goal or sinking fund with that ref. Call get_goals_and_funds for "
                "their refs, or ask the user which one they mean."
            )
        values = {
            "goal": goal,
            "target_amount": optional(arguments, "target_amount", parse_money),
            "target_date": optional(arguments, "target_date", parse_date, "target_date"),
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

    def check_draft(self, obj, earlier, today):
        if any(isinstance(d.obj, SinkingFund) and d.obj.pk == obj.pk for d in earlier):
            what = "goal" if obj.is_goal else "fund"
            raise ProposalError(
                f"You already proposed a change to this {what} in this answer. Propose each "
                f"{what}'s change once, with both the amount and the date if both change."
            )

    def _change(self, obj):
        amount, day = obj.current
        parts = []
        if obj.target_amount != amount:
            parts.append(f"target {cad(obj.target_amount)} (was {cad(amount)})")
        if obj.target_date != day:
            parts.append(f"target date {day_text(obj.target_date)} (was {day_text(day)})")
        return " and ".join(parts) or "no change"

    def summary(self, obj):
        what = "goal" if obj.is_goal else "sinking fund"
        return f"Change the {what} “{obj.name}”: {self._change(obj)}"

    def model_summary(self, obj):
        what = "goal" if obj.is_goal else "fund"
        return f"Change {what} {refs.ref(obj)}: {self._change(obj)}"

    def preview(self, obj):
        amount, day = obj.current
        before = budget_funds.Book(obj.user, timezone.localdate()).status_of(obj)
        after = _goal_status(obj.user, obj)
        rows = [
            ["Target", f"{cad(obj.target_amount)} (now {cad(amount)})"],
            ["Target date", f"{day_text(obj.target_date)} (now {day_text(day)})"],
        ]
        rows += _goal_rows(after)
        if not before.overdue:
            rows.append(["Now", f"{cad(before.per_month)} a month, {cad(before.per_week)} a week"])
        return {"rows": rows, "months": [], "notes": [GOAL_NOTE if obj.is_goal else FUND_NOTE]}

    def apply(self, actor, user, values):
        fields = {k: v for k, v in values.items() if k in ("target_amount", "target_date") and v}
        return [("update", budget_services.update_fund(actor, values["goal"], **fields))]

    def form(self, user, obj, data=None):
        from ..forms import GoalChangeForm

        return GoalChangeForm(data, instance=obj, user=user)


# --- Sinking funds: the same maths as goals, kind fund, may repeat ---

FUND_NOTE = (
    "Per month and per week are worked out by the app: what's left to save over the months "
    "(weeks) to the date, this one included. Sinking funds are a line of their own in the "
    "monthly plan, and what's still needed this month comes off safe to spend today."
)
REPEATS = list(FundFrequency.values)


class AddFund(AddGoal):
    name = "add_fund"
    label = "Add a sinking fund"
    description = (
        "Propose a sinking fund (money put by for a known cost, once or repeating). It's only "
        "a proposal: the user confirms it in the app. Use only what the user said; if the "
        "amount or date is missing, ask."
    )
    properties = {
        "name": LABEL,
        "target_amount": MONEY,
        "target_date": {**DATE, "description": "When it's needed (YYYY-MM-DD)."},
        "frequency": {"type": "string", "enum": REPEATS, "description": "Optional, default once."},
        "starting_amount": {**MONEY, "description": "Optional. Already put by."},
    }
    fields = {**AddGoal.fields, "frequency": "text"}

    def parse(self, user, arguments):
        return {
            "name": typed_name(arguments["name"], "fund"),
            "target_amount": parse_money(arguments["target_amount"]),
            "target_date": parse_date(arguments["target_date"], "target_date"),
            "starting_amount": optional(arguments, "starting_amount", parse_saved_money),
            "frequency": arguments.get("frequency") or FundFrequency.ONCE,
        }

    def _fields(self, values):
        return {k: v for k, v in values.items() if v is not None and k != "frequency"}

    def build(self, user, values):
        return SinkingFund(
            user=user,
            kind=FundKind.FUND,
            frequency=values.get("frequency") or FundFrequency.ONCE,
            **self._fields(values),
        )

    def summary(self, obj):
        repeats = ""
        if obj.frequency != FundFrequency.ONCE:
            repeats = f", {obj.get_frequency_display().lower()}"
        return (
            f"Add the sinking fund “{obj.name}”: {cad(obj.target_amount)} by "
            f"{day_text(obj.target_date)}{repeats}"
        )

    def model_summary(self, obj):
        return f"Add a sinking fund: {cad(obj.target_amount)} by {day_text(obj.target_date)}"

    def preview(self, obj):
        found = super().preview(obj)
        found["rows"][0] = ["Fund", obj.name]
        found["rows"].insert(3, ["Repeats", obj.get_frequency_display()])
        found["notes"][0] = FUND_NOTE
        return found

    def apply(self, actor, user, values):
        fund = budget_services.create_fund(
            actor,
            kind=FundKind.FUND,
            frequency=values.get("frequency") or FundFrequency.ONCE,
            **self._fields(values),
        )
        return [("create", fund)]

    def form(self, user, obj, data=None):
        from apps.budgets.forms import FundForm

        return FundForm(data, instance=obj, user=user)
