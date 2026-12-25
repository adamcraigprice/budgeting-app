"""Proposal kinds for term mode: adding a co-op or school term from its template, changing a
term's name or dates (named by the ref get_terms hands out), and turning term mode on or off.
A term's name comes from what the user typed in chat (scanner-checked like chat text); the AI
never sees a stored one, so `model_summary` leaves it out."""

from django.core.exceptions import ValidationError

from apps.planning import services as planning_services
from apps.planning.models import (
    Basis,
    IncomeKind,
    IncomePeriod,
    RecurringExpense,
    Term,
    TermKind,
)
from apps.planning.schedule import Frequency
from apps.users import services as user_services
from apps.users.models import UserSettings

from .. import refs
from .base import (
    DATE,
    LABEL,
    MONEY,
    Kind,
    ProposalError,
    cad,
    day_text,
    errors_text,
    on_year,
    optional,
    parse_date,
    parse_money,
    ref_property,
    typed_name,
)

PAY_FREQUENCIES = [f for f in Frequency.values if f != Frequency.ONCE]
LINKED_NOTE = (
    "Changing a term's dates doesn't move the income and expenses linked to it: change those "
    "too if they move."
)


def _dates(obj):
    return f"{day_text(obj.start_date)} to {day_text(obj.end_date)}"


def _term_mode_note(user):
    if user_services.term_mode_on(user):
        return []
    return [
        "Term mode is off, so the Terms page is hidden: the term is kept, and its items count "
        "in the plan by their dates. Turn term mode on in Settings to see it."
    ]


class AddTerm(Kind):
    name = "add_term"
    label = "Add a term"
    description = (
        "Propose a co-op or school term with its first and last day and, if the user gave "
        "them, what its template adds for those dates: pay each payment, monthly rent and a "
        "school term's tuition. It's only a proposal: the user confirms it in the app. Use "
        "only what the user said; ask for missing dates."
    )
    properties = {
        "kind": {"type": "string", "enum": list(TermKind.values)},
        "name": {**LABEL, "description": 'The user\'s name for it, e.g. "Fall 2027 term".'},
        "start_date": {**DATE, "description": "The first day (YYYY-MM-DD)."},
        "end_date": {**DATE, "description": "The last day (YYYY-MM-DD)."},
        "pay": {**MONEY, "description": "Optional. Pay each payment (CAD text)."},
        "pay_basis": {"type": "string", "enum": list(Basis.values)},
        "pay_frequency": {"type": "string", "enum": PAY_FREQUENCIES},
        "rent": {**MONEY, "description": "Optional. Rent each month (CAD text)."},
        "tuition": {**MONEY, "description": "Optional, school only. Tuition, paid once."},
    }
    required = ("kind", "name", "start_date", "end_date")
    fields = {
        "kind": "text",
        "name": "text",
        "start_date": "date",
        "end_date": "date",
        "pay": "money",
        "pay_basis": "text",
        "pay_frequency": "text",
        "rent": "money",
        "tuition": "money",
    }
    writes = (Term, IncomePeriod, RecurringExpense)
    leads_with_plan = True
    about = ("name",)

    def parse(self, user, arguments):
        values = {
            "kind": arguments["kind"],
            "name": typed_name(arguments["name"], "term"),
            "start_date": parse_date(arguments["start_date"], "start_date"),
            "end_date": parse_date(arguments["end_date"], "end_date"),
            "pay": optional(arguments, "pay", parse_money),
            "pay_basis": arguments.get("pay_basis") or None,
            "pay_frequency": arguments.get("pay_frequency") or None,
            "rent": optional(arguments, "rent", parse_money),
            "tuition": optional(arguments, "tuition", parse_money),
        }
        if values["tuition"] and values["kind"] != TermKind.SCHOOL:
            raise ProposalError("Only a school term has tuition: add it as a recurring expense.")
        if values["pay"] is None:
            values["pay_basis"] = values["pay_frequency"] = None
        return values

    def check_values(self, values, today):
        end = values["end_date"]
        if end >= today:
            return
        years = today.year - end.year + (on_year(end, today.year) < today)
        start = on_year(values["start_date"], values["start_date"].year + years)
        raise ProposalError(
            f"Those dates are over: today is {today.isoformat()}. The next time they come is "
            f"{start.isoformat()} to {on_year(end, end.year + years).isoformat()}: propose again "
            "with those dates, unless the user meant otherwise."
        )

    def build(self, user, values):
        """The unsaved term and the items its template would add (as
        `create_term_from_template` makes them), for the preview and the savings effect."""
        term = Term(
            user=user,
            kind=values["kind"],
            name=values["name"],
            start_date=values["start_date"],
            end_date=values["end_date"],
        )
        dates = {"start_date": term.start_date, "end_date": term.end_date}
        school = term.kind == TermKind.SCHOOL
        items = []
        if values.get("pay"):
            items.append(
                IncomePeriod(
                    user=user,
                    label=f"Part-time pay, {term.name}" if school else term.name,
                    kind=IncomeKind.SIDE if school else IncomeKind.COOP,
                    amount=values["pay"],
                    basis=values.get("pay_basis") or (Basis.NET if school else Basis.GROSS),
                    frequency=values.get("pay_frequency") or Frequency.BIWEEKLY,
                    **dates,
                )
            )
        if values.get("rent"):
            items.append(
                RecurringExpense(
                    user=user,
                    label=f"Rent, {term.name}",
                    amount=values["rent"],
                    frequency=Frequency.MONTHLY,
                    category=planning_services._expense_category(user, "Rent"),
                    **dates,
                )
            )
        if values.get("tuition") and school:
            items.append(
                RecurringExpense(
                    user=user,
                    label=f"Tuition, {term.name}",
                    amount=values["tuition"],
                    frequency=Frequency.ONCE,
                    category=planning_services._expense_category(user, "Education"),
                    **dates,
                )
            )
        term.items = items
        term.plan_changes = items
        return term

    def check(self, user, values):
        term = super().check(user, values)
        for item in term.items:
            try:
                item.full_clean()
            except ValidationError as error:
                raise ProposalError(errors_text(error)) from None
        return term

    def _with(self, term):
        parts = []
        for item in term.items:
            if isinstance(item, IncomePeriod):
                parts.append("pay")
            elif item.frequency == Frequency.ONCE:
                parts.append("tuition")
            else:
                parts.append("rent")
        if not parts:
            return ""
        listed = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
        return f", with {listed}"

    def summary(self, obj):
        kind = obj.get_kind_display().lower()
        return f"Add the {kind} term “{obj.name}”: {_dates(obj)}{self._with(obj)}"

    def model_summary(self, obj):
        kind = obj.get_kind_display().lower()
        return f"Add a {kind} term: {_dates(obj)}{self._with(obj)}"

    def preview(self, obj):
        rows = [
            ["Term", obj.name],
            ["Kind", obj.get_kind_display()],
            ["First day", day_text(obj.start_date)],
            ["Last day", day_text(obj.end_date)],
            ["Days", str(obj.days)],
        ]
        for item in obj.items:
            if isinstance(item, IncomePeriod):
                basis = item.get_basis_display().split(" (")[0].lower()
                rows.append(
                    ["Pay", f"{cad(item.amount)} {basis}, {item.get_frequency_display().lower()}"]
                )
            elif item.frequency == Frequency.ONCE:
                rows.append(["Tuition", f"{cad(item.amount)} once, on the first day"])
            else:
                rows.append(["Rent", f"{cad(item.amount)} monthly"])
        notes = [
            "Each item is linked to the term and can be edited afterwards; the plan counts them "
            "by their own dates."
        ]
        if any(getattr(i, "basis", None) == Basis.GROSS for i in obj.items):
            notes.append("Gross pay: the monthly plan counts it after estimated tax, CPP and EI.")
        notes += _term_mode_note(obj.user)
        return {"rows": rows, "months": [], "notes": notes}

    def apply(self, actor, user, values):
        term, items = planning_services.create_term_from_template(
            actor,
            kind=values["kind"],
            name=values["name"],
            start_date=values["start_date"],
            end_date=values["end_date"],
            pay=values.get("pay"),
            pay_basis=values.get("pay_basis"),
            pay_frequency=values.get("pay_frequency") or Frequency.BIWEEKLY,
            rent=values.get("rent"),
            tuition=values.get("tuition"),
        )
        return [("create", term), *(("create", item) for item in items)]

    def form(self, user, obj, data=None):
        from ..forms import TermTemplateProposalForm

        initial = {
            "name": obj.name,
            "start_date": obj.start_date,
            "end_date": obj.end_date,
        }
        for item in obj.items:
            if isinstance(item, IncomePeriod):
                initial.update(pay=item.amount, pay_basis=item.basis, pay_frequency=item.frequency)
            elif item.frequency == Frequency.ONCE:
                initial["tuition"] = item.amount
            else:
                initial["rent"] = item.amount
        return TermTemplateProposalForm(data, kind=obj.kind, initial=initial)


class UpdateTerm(Kind):
    name = "update_term"
    label = "Change a term"
    description = (
        "Propose new dates or a new name for one of the user's terms, named by its ref from "
        "get_terms (call it first). It's only a proposal: the user confirms it in the app. "
        "Linked income and expenses keep their own dates."
    )
    properties = {
        "ref": ref_property("get_terms"),
        "name": {**LABEL, "description": "Optional. A new name, in the user's words."},
        "start_date": {**DATE, "description": "Optional. A new first day."},
        "end_date": {**DATE, "description": "Optional. A new last day."},
    }
    required = ("ref",)
    fields = {"term": "term", "name": "text", "start_date": "date", "end_date": "date"}
    writes = (Term,)
    about = ("term",)
    CHANGES = ("name", "start_date", "end_date")

    def parse(self, user, arguments):
        if not user_services.term_mode_on(user):
            raise ProposalError("Term mode is off, so there are no terms to change.")
        term = refs.find(user, "term", arguments.get("ref"))
        if term is None:
            raise ProposalError(
                "There's no term with that ref. Call get_terms for the terms' refs, or ask the "
                "user which term they mean."
            )
        name = (arguments.get("name") or "").strip()
        values = {
            "term": term,
            "name": typed_name(name, "term") if name else None,
            "start_date": optional(arguments, "start_date", parse_date, "start_date"),
            "end_date": optional(arguments, "end_date", parse_date, "end_date"),
        }
        if not any(values[n] for n in self.CHANGES):
            raise ProposalError("Give a new name, start_date or end_date.")
        return values

    def build(self, user, values):
        term = values["term"]
        term.current = {n: getattr(term, n) for n in self.CHANGES}
        for name in self.CHANGES:
            if values.get(name) is not None:
                setattr(term, name, values[name])
        return term

    def check_draft(self, obj, earlier, today):
        if any(isinstance(d.obj, Term) and d.obj.pk == obj.pk for d in earlier):
            raise ProposalError("You already proposed a change to this term in this answer.")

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
        return f"Change the term “{obj.current['name']}”: {self._change(obj)}"

    def model_summary(self, obj):
        return f"Change term {refs.ref(obj)}: {self._change(obj, named=False)}"

    def preview(self, obj):
        before = obj.current
        rows = []
        if obj.name != before["name"]:
            rows.append(["New name", obj.name])
        rows += [
            ["First day", f"{day_text(obj.start_date)} (now {day_text(before['start_date'])})"],
            ["Last day", f"{day_text(obj.end_date)} (now {day_text(before['end_date'])})"],
            ["Days", str(obj.days)],
        ]
        return {"rows": rows, "months": [], "notes": [LINKED_NOTE]}

    def apply(self, actor, user, values):
        term = values["term"]
        changes = {n: values[n] for n in self.CHANGES if values.get(n) is not None}
        return [("update", planning_services.update_term(actor, term, **changes))]

    def form(self, user, obj, data=None):
        from ..forms import TermChangeForm

        return TermChangeForm(data, instance=obj, user=user)


class SetTermMode(Kind):
    name = "set_term_mode"
    label = "Turn term mode on or off"
    description = (
        "Propose turning term mode on (co-op and school terms get their own page) or off "
        "(hides them; nothing is deleted). It's only a proposal: the user confirms it in the app."
    )
    properties = {"on": {"type": "boolean"}}
    required = ("on",)
    fields = {"on": "bool"}
    writes = (UserSettings,)

    def parse(self, user, arguments):
        on = bool(arguments["on"])
        if user_services.term_mode_on(user) == on:
            raise ProposalError(f"Term mode is already {'on' if on else 'off'}.")
        return {"on": on}

    def build(self, user, values):
        settings = user_services.settings_for(user)
        settings.current = settings.term_mode
        settings.term_mode = values["on"]
        return settings

    def check_draft(self, obj, earlier, today):
        if any(d.kind.name == self.name for d in earlier):
            raise ProposalError("You already proposed turning term mode on or off.")

    def summary(self, obj):
        return f"Turn term mode {'on' if obj.term_mode else 'off'}"

    def preview(self, obj):
        now = "on" if obj.current else "off"
        rows = [["Term mode", f"{'On' if obj.term_mode else 'Off'} (now {now})"]]
        if obj.term_mode:
            note = (
                "Adds the Terms page (co-op and school terms with their own plan) and term links "
                "on income and expenses. The plan's numbers don't change."
            )
        else:
            note = (
                "Hides the Terms page and term links. Terms and their items stay, and the plan's "
                "numbers don't change."
            )
        return {"rows": rows, "months": [], "notes": [note]}

    def apply(self, actor, user, values):
        existed = UserSettings.objects.filter(user=user).exists()
        settings = user_services.set_term_mode(actor, values["on"], user=user)
        return [("update" if existed else "create", settings)]

    def form(self, user, obj, data=None):
        from ..forms import TermModeForm

        return TermModeForm(data, user=user, initial={"on": obj.term_mode})
