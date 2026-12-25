"""Proposal kinds for trips and one-off spending (docs/features/one-off-expenses.md): adding a
trip, changing a trip's name or dates (named by the ref get_trips hands out), and marking
transactions one-off, never one-off or automatic again (named by their "txn-" refs from
get_trips or find_transactions). Deleting a trip is `delete_item` (`deletes`).

A trip's name comes from what the user typed in chat (scanner-checked like chat text); the AI
never sees a stored one (decisions.md, "Trip details"), so `model_summary` and every preview
row the model is told leave it out, and a one-off's reason is its short word ("trip"), never
"In trip: <name>". Only a row's one-off choice changes: amounts, dates and categories stay, so
synced rows' amounts and dates are still off limits (`kinds.NEVER_AVAILABLE`)."""

from dataclasses import dataclass

from apps.planning import services as planning_services
from apps.planning.models import Trip
from apps.transactions import oneoffs
from apps.transactions import services as transaction_services
from apps.transactions.models import OneOff, Transaction, TransactionKind

from .. import refs
from .base import (
    DATE,
    LABEL,
    Kind,
    ProposalError,
    cad,
    day_text,
    optional,
    parse_date,
    ref_property,
    typed_name,
)
from .transactions import MAX_ROWS, PREVIEW_ROWS, TRANSACTION_REF, _missing_rows, _row_text

FORECAST_NOTE = (
    "Forecasts (runway, scenarios, averages, the month-end projection) leave one-off spending "
    "out; actual totals, charts and budgets don't change."
)
TRIP_NOTE = (
    "Every expense in a trip's dates is one-off spending, except recurring bills like rent and "
    "rows you marked never one-off."
)
OVERLAP_NOTE = "It overlaps another trip: a day they share belongs to the one that starts first."


def _dates(obj):
    return f"{day_text(obj.start_date)} to {day_text(obj.end_date)}"


def _left_out(user, trip, others):
    """What `trip` (saved or not) would leave out of forecasts, with the user's `others` trips."""
    found = oneoffs.OneOffs.for_user(user, trip.start_date, trip.end_date, [*others, trip])
    return found.trip_totals(trip)


def _left_out_text(totals):
    if not totals.count:
        return "Nothing yet: expenses in these dates will be"
    plural = "s" * (totals.count != 1)
    return f"{cad(totals.amount)} ({totals.count} expense{plural} so far)"


def _others(user, trip):
    return [t for t in Trip.objects.for_user(user) if t.pk != trip.pk]


def _overlaps(trip, others):
    return any(t.start_date <= trip.end_date and t.end_date >= trip.start_date for t in others)


def _trip_notes(trip, others):
    return [TRIP_NOTE, FORECAST_NOTE] + ([OVERLAP_NOTE] if _overlaps(trip, others) else [])


class AddTrip(Kind):
    name = "add_trip"
    label = "Add a trip"
    description = (
        "Propose a trip with its first and last day (at most 90 days, past or coming): every "
        "expense in its dates becomes one-off spending that forecasts leave out, except "
        "recurring bills. It's only a proposal: the user confirms it in the app. Use only "
        "what the user said; ask for missing dates."
    )
    properties = {
        "name": {**LABEL, "description": 'The user\'s name for it, e.g. "Montreal".'},
        "start_date": {**DATE, "description": "The first day (YYYY-MM-DD)."},
        "end_date": {**DATE, "description": "The last day (YYYY-MM-DD)."},
    }
    required = ("name", "start_date", "end_date")
    fields = {"name": "text", "start_date": "date", "end_date": "date"}
    writes = (Trip,)
    about = ("name",)

    def parse(self, user, arguments):
        return {
            "name": typed_name(arguments["name"], "trip"),
            "start_date": parse_date(arguments["start_date"], "start_date"),
            "end_date": parse_date(arguments["end_date"], "end_date"),
        }

    def build(self, user, values):
        return Trip(user=user, **values)

    def summary(self, obj):
        return f"Add the trip “{obj.name}”: {_dates(obj)}"

    def model_summary(self, obj):
        return f"Add a trip: {_dates(obj)}"

    def preview(self, obj):
        others = _others(obj.user, obj)
        rows = [
            ["Trip", obj.name],
            ["First day", day_text(obj.start_date)],
            ["Last day", day_text(obj.end_date)],
            ["Days", str(obj.days)],
            ["Left out of forecasts", _left_out_text(_left_out(obj.user, obj, others))],
        ]
        return {"rows": rows, "months": [], "notes": _trip_notes(obj, others)}

    def apply(self, actor, user, values):
        return [("create", planning_services.create_trip(actor, **values))]

    def form(self, user, obj, data=None):
        from apps.planning.forms import TripForm

        return TripForm(data, instance=obj, user=user)


class UpdateTrip(Kind):
    name = "update_trip"
    label = "Change a trip"
    description = (
        "Propose new dates or a new name for one of the user's trips, named by its ref from "
        "get_trips (call it first). It's only a proposal: the user confirms it in the app."
    )
    properties = {
        "ref": ref_property("get_trips"),
        "name": {**LABEL, "description": "Optional. A new name, in the user's words."},
        "start_date": {**DATE, "description": "Optional. A new first day."},
        "end_date": {**DATE, "description": "Optional. A new last day."},
    }
    required = ("ref",)
    fields = {"trip": "trip", "name": "text", "start_date": "date", "end_date": "date"}
    writes = (Trip,)
    about = ("trip",)
    changes = ("name", "start_date", "end_date")

    def parse(self, user, arguments):
        trip = refs.find(user, "trip", arguments.get("ref"))
        if trip is None:
            raise ProposalError(
                "There's no trip with that ref. Call get_trips for the trips' refs, or ask the "
                "user which trip they mean."
            )
        name = (arguments.get("name") or "").strip()
        values = {
            "trip": trip,
            "name": typed_name(name, "trip") if name else None,
            "start_date": optional(arguments, "start_date", parse_date, "start_date"),
            "end_date": optional(arguments, "end_date", parse_date, "end_date"),
        }
        if not any(values[n] for n in self.changes):
            raise ProposalError("Give a new name, start_date or end_date.")
        return values

    def build(self, user, values):
        trip = Trip.objects.get(pk=values["trip"].pk)
        trip.current = {n: getattr(trip, n) for n in self.changes}
        trip.current_left_out = _left_out(user, trip, _others(user, trip))
        for name in self.changes:
            if values.get(name) is not None:
                setattr(trip, name, values[name])
        return trip

    def check_draft(self, obj, earlier, today):
        if any(isinstance(d.obj, Trip) and d.obj.pk == obj.pk for d in earlier):
            raise ProposalError("You already proposed a change to this trip in this answer.")

    def _change(self, obj, named=True):
        before = obj.current
        parts = []
        if obj.name != before["name"]:
            parts.append(f"renamed “{obj.name}”" if named else "renamed")
        for name, words in (("start_date", "first day"), ("end_date", "last day")):
            if getattr(obj, name) != before[name]:
                parts.append(
                    f"{words} {day_text(getattr(obj, name))} (was {day_text(before[name])})"
                )
        return " and ".join(parts) or "no change"

    def summary(self, obj):
        return f"Change the trip “{obj.current['name']}”: {self._change(obj)}"

    def model_summary(self, obj):
        return f"Change trip {refs.ref(obj)}: {self._change(obj, named=False)}"

    def preview(self, obj):
        before = obj.current
        others = _others(obj.user, obj)
        rows = []
        if obj.name != before["name"]:
            rows.append(["New name", obj.name])
        rows += [
            ["First day", f"{day_text(obj.start_date)} (now {day_text(before['start_date'])})"],
            ["Last day", f"{day_text(obj.end_date)} (now {day_text(before['end_date'])})"],
            ["Days", str(obj.days)],
        ]
        after = _left_out(obj.user, obj, others)
        was = obj.current_left_out
        rows.append(["Left out of forecasts", f"{_left_out_text(after)} (now {cad(was.amount)})"])
        return {"rows": rows, "months": [], "notes": _trip_notes(obj, others)}

    def apply(self, actor, user, values):
        trip = values["trip"]
        changes = {n: values[n] for n in self.changes if values.get(n) is not None}
        return [("update", planning_services.update_trip(actor, trip, **changes))]

    def form(self, user, obj, data=None):
        from apps.planning.forms import TripForm

        return TripForm(data, instance=obj, user=user)


CHOICE_WORDS = {
    OneOff.YES: "always one-off",
    OneOff.NO: "never one-off",
    OneOff.AUTO: "automatic again",
}


def _status(reason, row):
    """A row's one-off status as the model may see it: the reason's short word, never a trip's
    name."""
    if row.one_off == OneOff.NO:
        return "never one-off (your choice)"
    if reason is None:
        return "not one-off"
    return f"one-off ({reason.short})"


@dataclass
class MarkOneOff:
    """The change a set_transaction_one_off proposal describes (nothing unsaved to clean)."""

    user: object
    rows: list
    one_off: str

    def full_clean(self):
        pass


class SetTransactionOneOff(Kind):
    name = "set_transaction_one_off"
    label = "Mark one-off spending"
    description = (
        "Propose marking expenses (refs from get_trips or find_transactions) as one-off "
        "spending that forecasts leave out (yes), never one-off (no), or back to the automatic "
        "rule (auto). Only that choice changes. It's only a proposal: the user confirms it in "
        "the app."
    )
    properties = {
        "refs": {"type": "array", "minItems": 1, "maxItems": MAX_ROWS, "items": TRANSACTION_REF},
        "one_off": {"type": "string", "enum": list(OneOff.values)},
    }
    required = ("refs", "one_off")
    fields = {"transactions": "transactions", "one_off": "text"}
    writes = (Transaction,)
    said_rows = ("One-off", "Transactions")
    about = ("transactions",)

    def parse(self, user, arguments):
        wanted = list(dict.fromkeys(arguments["refs"]))
        found = refs.find_many(user, "transaction", wanted)
        if len(found) != len(wanted):
            raise _missing_rows()
        rows = [found[value] for value in wanted]
        if any(row.kind != TransactionKind.EXPENSE or row.amount >= 0 for row in rows):
            raise ProposalError(
                "Only expenses (money out) can be one-off spending: leave the others out."
            )
        choice = arguments["one_off"]
        if choice not in OneOff.values:
            raise ProposalError("one_off must be yes, no or auto.")
        return {"transactions": rows, "one_off": choice}

    def build(self, user, values):
        rows = list(
            Transaction.objects.for_user(user)
            .filter(pk__in=[row.pk for row in values["transactions"]])
            .order_by("-date", "-created_at")
        )
        if len(rows) != len(values["transactions"]):
            raise ProposalError("One of its transactions no longer exists.")
        choice = values["one_off"]
        if choice not in OneOff.values:
            raise ProposalError("Pick automatic, always one-off or never one-off.")
        if all(row.one_off == choice for row in rows):
            raise ProposalError(f"Those transactions are already {CHOICE_WORDS[choice]}.")
        return MarkOneOff(user, rows, choice)

    def check_draft(self, obj, earlier, today):
        pks = {row.pk for row in obj.rows}
        for draft in earlier:
            if isinstance(draft.obj, MarkOneOff) and pks & {row.pk for row in draft.obj.rows}:
                raise ProposalError(
                    "You already proposed a one-off choice for some of these transactions in "
                    "this answer. Propose each transaction's choice once."
                )

    def _count(self, obj):
        rows = len(obj.rows)
        return f"{rows} transaction{'s' * (rows != 1)}"

    def summary(self, obj):
        if obj.one_off == OneOff.AUTO:
            return f"Put {self._count(obj)} back on the automatic one-off rule"
        return f"Mark {self._count(obj)} {CHOICE_WORDS[obj.one_off]}"

    def preview(self, obj):
        dates = [row.date for row in obj.rows]
        found = oneoffs.OneOffs.for_user(obj.user, min(dates), max(dates))
        rows = [
            ["One-off", CHOICE_WORDS[obj.one_off].capitalize()],
            ["Transactions", self._count(obj)],
        ]
        for row in obj.rows[:PREVIEW_ROWS]:
            rows.append([_row_text(row), f"now {_status(found.reason(row), row)}"])
        if len(obj.rows) > PREVIEW_ROWS:
            rows.append(["And", f"{len(obj.rows) - PREVIEW_ROWS} more"])
        notes = [FORECAST_NOTE]
        if obj.one_off == OneOff.AUTO:
            notes.append(
                f"Automatic: a one-off when it's in a trip's dates, or at least "
                f"{cad(oneoffs.MIN_AMOUNT)} and {oneoffs.MULTIPLE}x your usual purchase in its "
                "category; recurring charges never are."
            )
        return {"rows": rows, "months": [], "notes": notes}

    def apply(self, actor, user, values):
        change = self.check(user, values)
        written = []
        for row in change.rows:
            fresh = Transaction.objects.get(pk=row.pk)
            transaction_services.set_one_off(actor, fresh, change.one_off)
            written.append(("update", fresh))
        return written

    def form(self, user, obj, data=None):
        from ..forms import OneOffProposalForm

        return OneOffProposalForm(data, user=user, initial={"one_off": obj.one_off})
