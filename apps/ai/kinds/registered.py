"""Proposal kinds for registered accounts and the tax estimate: contribution room CRA gave for
a year, the FHSA details the room estimate needs, and a year's eligible tuition for the net pay
estimate's tuition credit. Each sets one value (making the row when there's none), so the verb
is `set_`; a room entry's note is never written or shown here."""

from django.utils import timezone

from apps.planning import contributions as planning_contributions
from apps.planning import services as planning_services
from apps.planning.models import ContributionRoom, RoomKind, TuitionYear
from apps.users import services as user_services
from apps.users.models import UserSettings

from .base import (
    MONEY,
    Kind,
    ProposalError,
    cad,
    optional,
    parse_saved_money,
    parse_signed_money,
)

ROOM_BASIS = {
    planning_contributions.ENTERED: "your CRA figure",
    planning_contributions.ESTIMATE: "the app's estimate",
    planning_contributions.MINIMUM: "at least this, from last year",
}


def _year(arguments, name, low, high):
    value = arguments.get(name)
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        raise ProposalError(f"{name} must be a year from {low} to {high}.")
    return value


def _same(kind, earlier, key, obj):
    return any(d.kind.name == kind.name and key(d.obj) == key(obj) for d in earlier)


class SetTuitionYear(Kind):
    name = "set_tuition_year"
    label = "Set a year's tuition"
    description = (
        "Propose a calendar year's eligible tuition (box 23 of the T2202) for the tuition "
        "credit in the net pay estimate. It's only a proposal: the user confirms it in the "
        "app. Use only what the user said."
    )
    properties = {
        "year": {"type": "integer", "minimum": 2000, "maximum": 2100},
        "tuition": {**MONEY, "description": "Eligible tuition for the year (CAD text)."},
        "carried_forward": {
            **MONEY,
            "description": "Optional. Unused tuition carried in, from the notice of assessment.",
        },
    }
    required = ("year", "tuition")
    fields = {"year": "int", "tuition": "money", "carried_forward": "money"}
    writes = (TuitionYear,)
    about = ("year",)

    def parse(self, user, arguments):
        return {
            "year": _year(arguments, "year", 2000, 2100),
            "tuition": parse_saved_money(arguments["tuition"]),
            "carried_forward": optional(arguments, "carried_forward", parse_saved_money),
        }

    def build(self, user, values):
        row = TuitionYear.objects.for_user(user).filter(year=values["year"]).first()
        if row is None:
            row = TuitionYear(user=user, year=values["year"])
            row.current = None
        else:
            row.current = (row.tuition, row.carried_forward)
        row.tuition = values["tuition"]
        if values.get("carried_forward") is not None:
            row.carried_forward = values["carried_forward"]
        return row

    def check_draft(self, obj, earlier, today):
        if _same(self, earlier, lambda row: row.year, obj):
            raise ProposalError(f"You already proposed tuition for {obj.year} in this answer.")

    def summary(self, obj):
        was = f" (was {cad(obj.current[0])})" if obj.current else ""
        return f"Set tuition for {obj.year}: {cad(obj.tuition)}{was}"

    def preview(self, obj):
        now = f" (now {cad(obj.current[0])})" if obj.current else " (none entered yet)"
        rows = [["Year", str(obj.year)], ["Eligible tuition", cad(obj.tuition) + now]]
        if obj.carried_forward is not None:
            rows.append(["Unused tuition carried in", cad(obj.carried_forward)])
        notes = [
            "The net pay estimate uses it for the federal tuition credit, which lowers the tax "
            "estimated on gross pay in the monthly plan."
        ]
        return {"rows": rows, "months": [], "notes": notes}

    def apply(self, actor, user, values):
        row = TuitionYear.objects.for_user(user).filter(year=values["year"]).first()
        fields = {"tuition": values["tuition"]}
        if values.get("carried_forward") is not None:
            fields["carried_forward"] = values["carried_forward"]
        if row is None:
            return [
                ("create", planning_services.create_tuition(actor, year=values["year"], **fields))
            ]
        return [("update", planning_services.update_tuition(actor, row, **fields))]

    def form(self, user, obj, data=None):
        from apps.planning.forms import TuitionYearForm

        return TuitionYearForm(data, instance=obj, user=user)


class SetContributionRoom(Kind):
    name = "set_contribution_room"
    label = "Set contribution room"
    description = (
        "Propose the contribution room CRA gives for one account type and year (TFSA room on "
        "January 1, FHSA participation room, RRSP deduction limit), from CRA My Account or the "
        "notice of assessment. It's only a proposal: the user confirms it in the app. Use only "
        "what the user said."
    )
    properties = {
        "kind": {"type": "string", "enum": list(RoomKind.values), "description": "Account type."},
        "year": {"type": "integer", "minimum": 2009, "maximum": 2100},
        "room": {**MONEY, "description": "CAD text; negative is an overcontribution CRA carried."},
    }
    required = ("kind", "year", "room")
    fields = {"kind": "text", "year": "int", "room": "money"}
    writes = (ContributionRoom,)
    about = ("kind", "year")

    def parse(self, user, arguments):
        return {
            "kind": arguments["kind"],
            "year": _year(arguments, "year", 2009, 2100),
            "room": parse_signed_money(arguments["room"]),
        }

    def _row(self, user, values):
        return (
            ContributionRoom.objects.for_user(user)
            .filter(kind=values["kind"], year=values["year"])
            .first()
        )

    def build(self, user, values):
        row = self._row(user, values)
        if row is None:
            row = ContributionRoom(user=user, kind=values["kind"], year=values["year"])
        row.current = row.room if row.pk else None
        row.room = values["room"]
        return row

    def check_draft(self, obj, earlier, today):
        if _same(self, earlier, lambda row: (row.kind, row.year), obj):
            raise ProposalError("You already proposed room for this account type and year.")

    def summary(self, obj):
        was = f" (was {cad(obj.current)})" if obj.current is not None else ""
        return f"Set {obj.get_kind_display()} room for {obj.year}: {cad(obj.room)}{was}"

    def preview(self, obj):
        rows = [
            ["Account type", obj.get_kind_display()],
            ["Year", str(obj.year)],
            ["Room", cad(obj.room)],
        ]
        book = planning_contributions.Book(obj.user, timezone.localdate())
        found = next((y for y in book[obj.kind].years if y.year == obj.year), None)
        if found is not None and found.room is not None:
            rows.append(["Now", f"{cad(found.room)} ({ROOM_BASIS[found.basis]})"])
        if found is not None:
            rows.append([f"Contributed toward {obj.year}", cad(found.contributed)])
        notes = [
            "CRA's figure always wins over the app's estimate. Room is per person: every account "
            "of the type shares it."
        ]
        return {"rows": rows, "months": [], "notes": notes}

    def apply(self, actor, user, values):
        row = self._row(user, values)
        if row is None:
            return [("create", planning_services.create_room(actor, **values))]
        return [("update", planning_services.update_room(actor, row, room=values["room"]))]

    def form(self, user, obj, data=None):
        from ..forms import RoomProposalForm

        return RoomProposalForm(data, instance=obj, user=user)


class SetFhsaDetails(Kind):
    name = "set_fhsa_details"
    label = "Set FHSA details"
    description = (
        "Propose the year the user's first FHSA opened and/or what they put into FHSAs before "
        "the app's records start, for the FHSA room estimate. It's only a proposal: the user "
        "confirms it in the app. Use only what the user said."
    )
    properties = {
        "opened_year": {"type": "integer", "minimum": 2023, "maximum": 2100},
        "contributed_before": {
            **MONEY,
            "description": "Optional. Put into FHSAs before the app's records start (CAD text).",
        },
    }
    required = ()
    fields = {"opened_year": "int", "contributed_before": "money"}
    writes = (UserSettings,)

    def parse(self, user, arguments):
        values = {
            "opened_year": _year(arguments, "opened_year", 2023, 2100),
            "contributed_before": optional(arguments, "contributed_before", parse_saved_money),
        }
        if values["opened_year"] is None and values["contributed_before"] is None:
            raise ProposalError("Give opened_year, contributed_before or both.")
        return values

    def build(self, user, values):
        settings = user_services.settings_for(user)
        settings.current = (settings.fhsa_opened_year, settings.fhsa_contributed_before)
        if values.get("opened_year") is not None:
            settings.fhsa_opened_year = values["opened_year"]
        if values.get("contributed_before") is not None:
            settings.fhsa_contributed_before = values["contributed_before"]
        return settings

    def check_draft(self, obj, earlier, today):
        if any(d.kind.name == self.name for d in earlier):
            raise ProposalError("You already proposed FHSA details in this answer.")

    def _change(self, obj):
        opened, before = obj.current
        parts = []
        if obj.fhsa_opened_year != opened:
            parts.append(f"first FHSA opened {obj.fhsa_opened_year} (was {opened or 'not set'})")
        if obj.fhsa_contributed_before != before:
            was = cad(before) if before is not None else "not set"
            parts.append(f"{cad(obj.fhsa_contributed_before)} before the app's records (was {was})")
        return " and ".join(parts) or "no change"

    def summary(self, obj):
        return f"Set FHSA details: {self._change(obj)}"

    def preview(self, obj):
        opened, before = obj.current
        given = obj.fhsa_contributed_before
        rows = [
            [
                "Year your first FHSA opened",
                f"{obj.fhsa_opened_year or 'Not set'} (now {opened or 'not set'})",
            ],
            [
                "Contributed before the app's records",
                f"{cad(given) if given is not None else 'Not set'}"
                f" (now {cad(before) if before is not None else 'not set'})",
            ],
        ]
        notes = [
            "The FHSA room estimate starts the year the first FHSA opened: $8,000 a year plus up "
            "to $8,000 carried forward, $40,000 in all; earlier contributions count toward it."
        ]
        return {"rows": rows, "months": [], "notes": notes}

    def apply(self, actor, user, values):
        existed = UserSettings.objects.filter(user=user).exists()
        settings = self.build(user, values)
        saved = user_services.set_fhsa_settings(
            actor,
            opened_year=settings.fhsa_opened_year,
            contributed_before=settings.fhsa_contributed_before,
            user=user,
        )
        return [("update" if existed else "create", saved)]

    def form(self, user, obj, data=None):
        from ..forms import FhsaProposalForm

        initial = {
            "opened_year": obj.fhsa_opened_year,
            "contributed_before": obj.fhsa_contributed_before,
        }
        return FhsaProposalForm(data, initial=initial)
