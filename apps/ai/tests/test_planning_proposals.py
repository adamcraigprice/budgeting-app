"""The planning propose tools: update_plan_item and end_plan_item (income and recurring
expenses named by their refs; a change from a date splits the item), add_detected_expense (a
detected recurring charge by its ref), add_term (the term templates), update_term,
set_term_mode, set_tuition_year, set_contribution_room and set_fhsa_details. Python previews,
the savings effect, tweak and confirm through the services, audited as the AI."""

import json
from datetime import date
from decimal import Decimal

import pytest

from apps.ai import chat, proposals, refs, toolsets
from apps.ai.providers import RawToolCall
from apps.ai.schema import validate
from apps.banking.models import Account
from apps.core.audit import Actor
from apps.core.models import AuditEvent
from apps.core.timebudget import TimeBudget
from apps.planning import recurring
from apps.planning.models import (
    ContributionRoom,
    ExpenseSource,
    IncomePeriod,
    RecurringExpense,
    Term,
    TuitionYear,
)
from apps.transactions.models import Category, Transaction
from apps.users.models import UserSettings
from apps.users.services import set_term_mode, settings_for

from .conftest import make_key, make_settings, reply

pytestmark = pytest.mark.django_db

TODAY = date(2026, 10, 24)


@pytest.fixture(autouse=True)
def today(monkeypatch):
    monkeypatch.setattr("django.utils.timezone.localdate", lambda *args: TODAY)
    return TODAY


@pytest.fixture
def ready(alice):
    make_key(alice)
    make_settings(alice, enabled=True)
    return alice


def rent(user, **fields):
    values = {
        "label": "Rent to Jordan",
        "amount": Decimal("1400.00"),
        "frequency": "monthly",
        "start_date": date(2026, 9, 1),
        **fields,
    }
    return RecurringExpense.objects.create(user=user, **values)


def job(user, **fields):
    values = {
        "label": "Library job",
        "kind": "side",
        "amount": Decimal("600.00"),
        "basis": "net",
        "frequency": "biweekly",
        "start_date": date(2026, 9, 4),
        **fields,
    }
    return IncomePeriod.objects.create(user=user, **values)


def propose(user, name, arguments):
    [saved] = proposals.save(user, None, None, [proposals.draft(user, name, arguments)])
    return saved


def audited(model_label, action):
    return AuditEvent.objects.filter(object_type=model_label, action=action)


def test_every_new_tool_is_strict_and_in_a_toolset():
    for name in (
        "update_plan_item",
        "end_plan_item",
        "add_detected_expense",
        "add_term",
        "update_term",
        "set_term_mode",
        "set_tuition_year",
        "set_contribution_room",
        "set_fhsa_details",
    ):
        tool = proposals.KINDS[name].tool()
        assert tool["parameters"]["additionalProperties"] is False
        assert toolsets.of(name) is not None, name
    assert proposals.KINDS["end_plan_item"].verb == "end"
    assert proposals.KINDS["set_term_mode"].verb == "set"


# --- update_plan_item ---


def test_a_change_from_a_date_splits_the_item(alice):
    expense = rent(alice)
    found = proposals.draft(
        alice,
        "update_plan_item",
        {"ref": refs.ref(expense), "amount": "1,450", "from_date": "2027-01-01"},
        today=TODAY,
    )
    obj = found.obj
    # The old item ends the day before the next payment on or after Jan 1; a copy goes on.
    assert obj.end_date == date(2026, 12, 31)
    assert (obj.split.start_date, obj.split.amount, obj.split.label) == (
        date(2027, 1, 1),
        Decimal("1450.00"),
        "Rent to Jordan",
    )
    assert found.summary == (
        "Change the expense “Rent to Jordan”: $1,450.00 each payment (was $1,400.00), "
        "from Jan 1, 2027"
    )
    assert found.model_summary.startswith(f"Change {refs.ref(expense)}: $1,450.00")
    assert "Jordan" not in json.dumps(found.tool_result())
    rows = dict(found.preview["rows"])
    assert rows["Until then"] == "$1,400.00 monthly to Dec 31, 2026"
    assert rows["Each payment"] == "$1,450.00"
    # The bundle's effect sees both: $50 less a month from January.
    effect = proposals.bundle_result(alice, [found], TODAY)["effect_on_projected_monthly_savings"]
    assert effect["months_changed"][0][0] == "Jan 2027"
    assert effect["months_changed"][0][3] == "-$50.00"


def test_a_split_keeps_the_payment_day(alice):
    expense = rent(alice, start_date=date(2026, 9, 15))
    found = proposals.draft(
        alice,
        "update_plan_item",
        {"ref": refs.ref(expense), "amount": "1450", "from_date": "2027-01-01"},
    )
    assert found.obj.split.start_date == date(2027, 1, 15)
    assert found.obj.end_date == date(2027, 1, 14)


def test_confirming_a_split_ends_the_old_and_adds_the_new_as_the_ai(alice):
    expense = rent(alice)
    proposal = propose(
        alice,
        "update_plan_item",
        {"ref": refs.ref(expense), "amount": "1450", "from_date": "2027-01-01"},
    )
    proposals.confirm(alice, proposal)
    expense.refresh_from_db()
    assert expense.end_date == date(2026, 12, 31) and expense.amount == Decimal("1400.00")
    new = RecurringExpense.objects.exclude(pk=expense.pk).get()
    assert (new.amount, new.start_date, new.end_date, new.label, new.source) == (
        Decimal("1450.00"),
        date(2027, 1, 1),
        None,
        "Rent to Jordan",
        ExpenseSource.AI,
    )
    for action in ("update", "create"):
        event = audited("planning.recurringexpense", action).get()
        assert (event.actor_type, event.proposal) == ("ai", proposal)
    proposal.refresh_from_db()
    assert [a["action"] for a in proposal.applied] == ["update", "create"]


def test_a_change_without_a_date_edits_the_item(alice):
    income = job(alice)
    proposal = propose(
        alice, "update_plan_item", {"ref": refs.ref(income), "amount": "650", "basis": "gross"}
    )
    assert proposal.summary == (
        "Change income “Library job”: $650.00 each payment (was $600.00) and gross (was net)"
    )
    proposals.confirm(alice, proposal)
    income.refresh_from_db()
    assert (income.amount, income.basis, income.end_date) == (Decimal("650.00"), "gross", None)
    assert IncomePeriod.objects.count() == 1


@pytest.mark.parametrize(
    "arguments, problem",
    [
        ({"ref": "exp-nope"}, "get_plan_items"),
        ({"amount": "5", "basis": "gross"}, "income only"),
        ({}, "Give what changes"),
        ({"amount": "5", "from_date": "2027-01-01", "start_date": "2027-01-01"}, "not both"),
        ({"category": "Nope"}, "no expense category"),
        ({"amount": "5", "from_date": "2099-01-01", "ref_end": True}, "no payments left"),
    ],
)
def test_update_plan_item_errors(alice, arguments, problem):
    expense = rent(alice, end_date=date(2027, 6, 30))
    arguments = {"ref": refs.ref(expense), **arguments}
    arguments.pop("ref_end", None)
    with pytest.raises(proposals.ProposalError) as error:
        proposals.draft(alice, "update_plan_item", arguments)
    assert problem in error.value.message


def test_another_users_ref_matches_nothing(alice, bob):
    bobs = rent(bob)
    with pytest.raises(proposals.ProposalError, match="get_plan_items"):
        proposals.draft(alice, "update_plan_item", {"ref": refs.ref(bobs), "amount": "5"})
    with pytest.raises(proposals.ProposalError, match="get_plan_items"):
        proposals.draft(alice, "end_plan_item", {"ref": refs.ref(bobs), "end_date": "2027-01-31"})


def test_one_change_per_item_in_a_bundle(alice):
    expense = rent(alice)
    first = proposals.draft(alice, "update_plan_item", {"ref": refs.ref(expense), "amount": "5"})
    with pytest.raises(proposals.ProposalError, match="already proposed"):
        proposals.draft(
            alice, "end_plan_item", {"ref": refs.ref(expense), "end_date": "2027-01-31"}, [first]
        )


def test_tweaking_a_change_keeps_it_pending(alice):
    expense = rent(alice)
    proposal = propose(alice, "update_plan_item", {"ref": refs.ref(expense), "amount": "1450"})
    form = proposals.tweak_form(proposal)
    assert "basis" not in form.fields and "category" in form.fields
    form = proposals.tweak_form(proposal, {"amount": "1500.00", "from_date": "2027-02-01"})
    assert form.is_valid(), form.errors
    proposals.tweak(alice, proposal, form)
    proposal.refresh_from_db()
    assert proposal.tweaked and proposal.status == "pending"
    assert proposal.summary.endswith("$1,500.00 each payment (was $1,400.00), from Feb 1, 2027")


# --- end_plan_item ---


def test_end_plan_item_previews_what_it_drops_and_confirms(alice):
    income = job(alice)
    found = proposals.draft(
        alice, "end_plan_item", {"ref": refs.ref(income), "end_date": "2026-11-30"}
    )
    assert found.summary == "End income “Library job”: last day Nov 30, 2026 (was no end date)"
    rows = dict(found.preview["rows"])
    assert rows["No longer planned"] == "26 payments, $15,600.00, in the year after"
    proposal = propose(alice, "end_plan_item", {"ref": refs.ref(income), "end_date": "2026-11-30"})
    assert proposal.verb == "end"
    proposals.confirm(alice, proposal)
    income.refresh_from_db()
    assert income.end_date == date(2026, 11, 30)
    assert audited("planning.incomeperiod", "update").get().actor_type == "ai"


def test_the_year_after_an_end_is_twelve_monthly_payments(alice):
    """Ending the day before a payment, as the app suggests, counted that day twice (ISSUE-417)."""
    expense = rent(alice, amount=Decimal("18.99"), start_date=date(2026, 9, 15))
    for day in ("2027-01-14", "2027-01-20"):
        found = proposals.draft(alice, "end_plan_item", {"ref": refs.ref(expense), "end_date": day})
        rows = dict(found.preview["rows"])
        assert rows["No longer planned"] == "12 payments, $227.88, in the year after"


def test_a_one_off_has_no_end(alice):
    once = rent(alice, frequency="once", start_date=date(2026, 12, 1))
    with pytest.raises(proposals.ProposalError, match="one-off"):
        proposals.draft(alice, "end_plan_item", {"ref": refs.ref(once), "end_date": "2027-01-01"})


def test_an_end_before_the_start_is_refused(alice):
    expense = rent(alice)
    with pytest.raises(proposals.ProposalError, match="before the start"):
        proposals.draft(
            alice, "end_plan_item", {"ref": refs.ref(expense), "end_date": "2026-01-01"}
        )


# --- add_detected_expense ---


def detected(user, merchant="Spotify", amount="11.99"):
    card = Account.objects.create(user=user, name="Jordan's Visa", type="credit_card")
    for months in (3, 2, 1, 0):
        Transaction.objects.create(
            user=user,
            account=card,
            date=recurring.months_before(date(2026, 10, 3), months),
            amount=Decimal(f"-{amount}"),
            currency="CAD",
            merchant_name=merchant,
            category=Category.objects.get(user=user, name="Subscriptions"),
            kind="expense",
        )
    [candidate] = recurring.audit(user, TODAY).candidates
    return candidate


def test_get_subscriptions_hands_out_detected_refs_and_the_kind_confirms_one(alice):
    candidate = detected(alice)
    ref = refs.detected_ref(alice, candidate.merchant_key)
    data, _ = chat.run_tool(alice, "get_subscriptions", {}, TODAY)
    assert data["detected_not_confirmed"][0]["ref"] == ref
    found = proposals.draft(alice, "add_detected_expense", {"ref": ref})
    assert found.summary == "Add the detected charge “Spotify”: $11.99 monthly"
    assert found.model_summary == f"Add detected charge {ref}: $11.99 monthly"
    rows = dict(found.preview["rows"])
    assert rows["Charges found"] == "4" and rows["Subscription"] == "Yes"
    proposal = propose(alice, "add_detected_expense", {"ref": ref, "is_subscription": False})
    proposals.confirm(alice, proposal)
    expense = RecurringExpense.objects.get()
    assert (expense.source, expense.amount, expense.is_subscription, expense.start_date) == (
        ExpenseSource.DETECTED,
        Decimal("11.99"),
        False,
        date(2026, 10, 3),
    )
    assert audited("planning.recurringexpense", "create").get().proposal == proposal
    assert recurring.audit(alice, TODAY).candidates == []


def test_a_detected_ref_is_mine_and_on_offer(alice, bob):
    candidate = detected(bob)
    with pytest.raises(proposals.ProposalError, match="get_subscriptions"):
        proposals.draft(
            alice,
            "add_detected_expense",
            {"ref": refs.detected_ref(bob, candidate.merchant_key)},
        )
    mine = detected(alice)
    proposal = propose(
        alice, "add_detected_expense", {"ref": refs.detected_ref(alice, mine.merchant_key)}
    )
    rent(alice, label="Spotify", amount=Decimal("11.99"))  # confirmed on the page meanwhile
    assert proposals.present(proposal).problem == "That detected charge isn't on offer any more."


# --- Terms ---

TERM = {
    "kind": "school",
    "name": "Fall 2027 term",
    "start_date": "2027-09-02",
    "end_date": "2027-12-19",
    "rent": "900",
    "tuition": "4,200",
}


def test_add_term_fills_in_the_template(alice):
    found = proposals.draft(alice, "add_term", TERM, today=TODAY)
    assert found.summary == (
        "Add the school term “Fall 2027 term”: Sep 2, 2027 to Dec 19, 2027, with rent and tuition"
    )
    assert "Fall" not in found.model_summary
    rows = dict(found.preview["rows"])
    assert (
        rows["Rent"] == "$900.00 monthly" and rows["Tuition"] == "$4,200.00 once, on the first day"
    )
    assert any("Term mode is off" in note for note in found.preview["notes"])
    effect = proposals.bundle_result(alice, [found], TODAY)["effect_on_projected_monthly_savings"]
    assert effect is not None
    proposal = propose(alice, "add_term", TERM)
    proposals.confirm(alice, proposal)
    term = Term.objects.get()
    assert (term.kind, term.name) == ("school", "Fall 2027 term")
    items = sorted(RecurringExpense.objects.all(), key=lambda e: e.amount)
    assert [(e.amount, e.frequency, e.term) for e in items] == [
        (Decimal("900.00"), "monthly", term),
        (Decimal("4200.00"), "once", term),
    ]
    assert items[0].category.name == "Rent" and items[1].category.name == "Education"
    assert audited("planning.term", "create").get().proposal == proposal


@pytest.mark.parametrize(
    "changes, problem",
    [
        ({"kind": "coop"}, "Only a school term"),
        ({"name": "Card 4111 1111 1111 1111"}, "term's name"),
        ({"start_date": "2026-01-05", "end_date": "2026-04-30"}, "Those dates are over"),
        ({"end_date": "2027-01-01"}, "before the start"),
    ],
)
def test_add_term_errors(alice, changes, problem):
    with pytest.raises(proposals.ProposalError) as error:
        proposals.draft(alice, "add_term", {**TERM, **changes}, today=TODAY)
    assert problem in error.value.message


def test_a_coop_term_with_pay_is_gross_biweekly_by_default(alice):
    coop = {"kind": "coop", "name": "Winter co-op", "start_date": "2027-01-04"}
    coop.update(end_date="2027-04-30", pay="2,400")
    proposal = propose(alice, "add_term", coop)
    form = proposals.tweak_form(proposal)
    assert "tuition" not in form.fields
    proposals.confirm(alice, proposal)
    pay = IncomePeriod.objects.get()
    assert (pay.kind, pay.basis, pay.frequency, pay.amount) == (
        "coop",
        "gross",
        "biweekly",
        Decimal("2400.00"),
    )


def test_update_term_needs_term_mode_and_a_ref(alice, bob):
    term = Term.objects.create(
        user=alice,
        kind="school",
        name="Jordan's term",
        start_date=date(2027, 1, 5),
        end_date=date(2027, 4, 30),
    )
    arguments = {"ref": refs.ref(term), "end_date": "2027-04-23"}
    with pytest.raises(proposals.ProposalError, match="Term mode is off"):
        proposals.draft(alice, "update_term", arguments)
    assert "update_term" not in [t["name"] for t in chat.tools_for(alice)]
    set_term_mode(Actor.for_user(alice), True)
    assert "update_term" in [t["name"] for t in chat.tools_for(alice)]
    with pytest.raises(proposals.ProposalError, match="get_terms"):
        proposals.draft(alice, "update_term", {"ref": "term-abcdefgh", "end_date": "2027-04-23"})
    found = proposals.draft(alice, "update_term", arguments)
    assert (
        found.summary == "Change the term “Jordan's term”: last day Apr 23, 2027 (was Apr 30, 2027)"
    )
    assert "Jordan" not in json.dumps(found.tool_result())
    proposal = propose(alice, "update_term", arguments)
    proposals.confirm(alice, proposal)
    term.refresh_from_db()
    assert term.end_date == date(2027, 4, 23) and term.name == "Jordan's term"


def test_set_term_mode(alice):
    with pytest.raises(proposals.ProposalError, match="already off"):
        proposals.draft(alice, "set_term_mode", {"on": False})
    proposal = propose(alice, "set_term_mode", {"on": True})
    assert proposal.summary == "Turn term mode on"
    assert (
        proposals.bundle_result(alice, [proposals.draft(alice, "set_term_mode", {"on": True})])[
            "effect_on_projected_monthly_savings"
        ]
        is None
    )
    proposals.confirm(alice, proposal)
    assert settings_for(alice).term_mode is True
    assert audited("users.usersettings", "create").get().proposal == proposal


# --- Registered accounts and tuition ---


def test_set_tuition_year_creates_then_updates(alice):
    proposal = propose(alice, "set_tuition_year", {"year": 2026, "tuition": "6,800"})
    assert proposal.summary == "Set tuition for 2026: $6,800.00"
    proposals.confirm(alice, proposal)
    row = TuitionYear.objects.get()
    assert (row.year, row.tuition, row.carried_forward) == (2026, Decimal("6800.00"), None)
    found = proposals.draft(
        alice, "set_tuition_year", {"year": 2026, "tuition": "7000", "carried_forward": "1200"}
    )
    assert found.summary == "Set tuition for 2026: $7,000.00 (was $6,800.00)"
    proposals.confirm(
        alice,
        propose(
            alice, "set_tuition_year", {"year": 2026, "tuition": "7000", "carried_forward": "1200"}
        ),
    )
    row.refresh_from_db()
    assert (row.tuition, row.carried_forward) == (Decimal("7000.00"), Decimal("1200.00"))
    assert audited("planning.tuitionyear", "update").get().actor_type == "ai"


def test_set_contribution_room_keeps_the_note_and_allows_an_overcontribution(alice):
    row = ContributionRoom.objects.create(
        user=alice, kind="tfsa", year=2026, room=Decimal("7000"), note="From Jordan's NOA"
    )
    found = proposals.draft(
        alice, "set_contribution_room", {"kind": "tfsa", "year": 2026, "room": "13,500"}
    )
    assert found.summary == "Set TFSA room for 2026: $13,500.00 (was $7,000.00)"
    rows = dict(found.preview["rows"])
    assert rows["Now"] == "$7,000.00 (your CRA figure)"
    assert "Jordan" not in json.dumps(found.tool_result())
    proposals.confirm(
        alice,
        propose(alice, "set_contribution_room", {"kind": "tfsa", "year": 2026, "room": "13500"}),
    )
    row.refresh_from_db()
    assert (row.room, row.note) == (Decimal("13500.00"), "From Jordan's NOA")
    proposal = propose(
        alice, "set_contribution_room", {"kind": "rrsp", "year": 2026, "room": "-500"}
    )
    form = proposals.tweak_form(proposal)
    assert set(form.fields) == {"kind", "year", "room"}
    proposals.confirm(alice, proposal)
    assert ContributionRoom.objects.get(kind="rrsp").room == Decimal("-500.00")
    with pytest.raises(proposals.ProposalError, match="FHSAs started in 2023"):
        proposals.draft(alice, "set_contribution_room", {"kind": "fhsa", "year": 2022, "room": "1"})


def test_set_fhsa_details_keeps_what_isnt_given(alice):
    proposals.confirm(
        alice,
        propose(alice, "set_fhsa_details", {"opened_year": 2024, "contributed_before": "3000"}),
    )
    proposal = propose(alice, "set_fhsa_details", {"opened_year": 2025})
    assert proposal.summary == "Set FHSA details: first FHSA opened 2025 (was 2024)"
    proposals.confirm(alice, proposal)
    settings = UserSettings.objects.get(user=alice)
    assert (settings.fhsa_opened_year, settings.fhsa_contributed_before) == (
        2025,
        Decimal("3000.00"),
    )
    with pytest.raises(proposals.ProposalError, match="Give opened_year"):
        proposals.draft(alice, "set_fhsa_details", {})


# --- In a chat turn ---


def test_a_chat_turn_reads_plan_refs_then_proposes_a_change(ready, fake_llm):
    expense = rent(ready)
    ref = refs.ref(expense)
    change = {"ref": ref, "amount": "1450.00", "from_date": "2027-01-01"}
    fake_llm.replies = [
        reply(tool_calls=[RawToolCall("c1", "get_plan_items", "{}")]),
        reply(tool_calls=[RawToolCall("c2", "update_plan_item", json.dumps(change))]),
        reply("Proposed. Confirm it below."),
    ]
    turn = chat.ask(
        ready, None, "My rent goes up to $1,450 in January", TimeBudget(200), today=TODAY
    )
    assert "update_plan_item" in [t["name"] for t in fake_llm.calls[0][3].tools]
    assert [p.tool for p in turn.proposals] == ["update_plan_item"]
    assert turn.proposals[0].verb == "update"
    validate(proposals.KINDS["update_plan_item"].tool()["parameters"], change)
    assert str(expense.pk) not in json.dumps([m for c in fake_llm.calls for m in c[3].messages])
