"""The trip and one-off tools: get_trips (trips by ref with what each leaves out of forecasts,
and the last 12 months' one-offs by ref), add_trip, update_trip, set_transaction_one_off and
delete_item with a trip's ref. A trip's name reaches the model through get_trips only (your
decision): not in a summary it's told, a preview row it's sent, or a one-off's reason."""

import json
from datetime import date
from decimal import Decimal

import pytest

from apps.ai import chat, prompt_data, proposals, refs, toolsets
from apps.ai.providers import RawToolCall
from apps.ai.schema import validate
from apps.banking.models import Account
from apps.core.audit import Actor
from apps.core.models import AuditEvent
from apps.core.timebudget import TimeBudget
from apps.planning import services as planning_services
from apps.planning.models import Trip
from apps.transactions.models import Category, Transaction

from .conftest import make_key, make_settings, reply

pytestmark = pytest.mark.django_db

TODAY = date(2026, 10, 24)
NAME = "Montreal with Priya"
ONE_OFF = "set_transaction_one_off"


@pytest.fixture(autouse=True)
def today(monkeypatch):
    monkeypatch.setattr("django.utils.timezone.localdate", lambda *args: TODAY)
    return TODAY


def propose(user, name, arguments):
    [saved] = proposals.save(user, None, None, [proposals.draft(user, name, arguments)])
    return saved


def make_trip(user, start=date(2026, 10, 3), end=date(2026, 10, 10), name=NAME):
    return planning_services.create_trip(
        Actor.for_user(user), name=name, start_date=start, end_date=end
    )


def make_account(user):
    return Account.objects.create(user=user, name="Jordan's chequing", type="chequing")


def add_row(user, account, merchant, amount, day, **fields):
    return Transaction.objects.create(
        user=user,
        account=account,
        date=day,
        amount=Decimal(amount),
        merchant_name=merchant,
        kind=fields.pop("kind", "expense"),
        category=fields.pop("category", Category.objects.get(user=user, name="Dining")),
        **fields,
    )


def audited(model_label, proposal, action):
    event = AuditEvent.objects.filter(object_type=model_label, action=action).latest("created_at")
    assert (event.actor_type, event.proposal) == ("ai", proposal)
    return event


def told(found):
    """What the model is told about a draft."""
    return json.dumps(found.tool_result())


# --- get_trips ---


def test_get_trips_lists_trips_by_ref_name_and_dates(alice, bob):
    account = make_account(alice)
    trip = make_trip(alice)
    make_trip(bob, name="Bob's trip")
    row = add_row(alice, account, "Poutine place", "-40.00", date(2026, 10, 5))
    add_row(alice, account, "Corner store", "-12.00", date(2026, 10, 20))
    result = prompt_data.trips(alice, TODAY)
    assert result["trips"] == [
        {
            "ref": refs.ref(trip),
            "name": NAME,
            "start": "2026-10-03",
            "end": "2026-10-10",
            "days": 8,
            "status": "past",
            "one_off_spending_cad": "40.00",
            "expenses": 1,
        }
    ]
    one_offs = result["one_offs_last_12_months"]
    assert one_offs["amount_cad"] == "40.00" and one_offs["made_up_of"] == "1 trip"
    assert one_offs["newest"] == [
        {
            "ref": refs.ref(row),
            "date": "2026-10-05",
            "merchant": "Poutine place",
            "amount": "-40.00",
            "currency": "CAD",
            "category": "Dining",
            "why": "trip",
        }
    ]
    assert list(result) == ["trips", "more_trips_not_shown", "one_offs_last_12_months", "note"]
    sent = json.dumps(result).replace(NAME, "")  # the trip's own name only (your decision)
    assert "Bob" not in sent and "Jordan" not in sent and str(trip.pk) not in sent


def test_get_trips_status_and_the_no_data_answer(alice):
    assert "error" in prompt_data.trips(alice, TODAY)
    make_trip(alice, date(2026, 10, 20), date(2026, 10, 30))
    make_trip(alice, date(2026, 12, 18), date(2026, 12, 27))
    listed = prompt_data.trips(alice, TODAY)["trips"]
    assert [t["status"] for t in listed] == ["coming", "under way"]


def test_get_trips_runs_as_a_chat_tool(alice):
    make_trip(alice)
    result, label = chat.run_tool(alice, "get_trips", {}, TODAY)
    assert label == "Trips and one-off spending" and result["trips"]
    validate(chat.ALL_TOOLS["get_trips"]["parameters"], {})


# --- Toolsets ---


def test_the_trip_tools_sit_in_the_trips_toolset():
    assert toolsets.TOOLSETS["trips"].tools == (
        "get_trips",
        "add_trip",
        "update_trip",
        "set_transaction_one_off",
    )
    assert toolsets.PAGES["trips"] == "trips"


@pytest.mark.parametrize(
    "question, wanted",
    [
        ("The Montreal trip was March 3 to 10", {"trips"}),
        ("I'm going on vacation in December", {"trips"}),
        ("That $1,200 laptop was a one-off", {"trips", "transactions"}),
        ("Unmark the Costco purchase", {"trips", "transactions"}),
        ("Delete the Lisbon trip", {"trips", "deletes"}),
    ],
)
def test_question_words_pick_the_trips_toolset(question, wanted):
    assert wanted <= set(toolsets.from_words(question))


def test_spending_on_the_travel_category_does_not_pick_trips():
    assert "trips" not in toolsets.from_words("How much did I spend on travel last month?")


# --- add_trip ---


def test_add_trip_proposes_a_trip_and_says_what_it_leaves_out(alice):
    add_row(alice, make_account(alice), "Hotel", "-300.00", date(2026, 12, 19))
    arguments = {"name": "Montreal", "start_date": "2026-12-18", "end_date": "2026-12-27"}
    validate(proposals.KINDS["add_trip"].tool()["parameters"], arguments)
    found = proposals.draft(alice, "add_trip", arguments, today=TODAY)
    assert found.summary == "Add the trip “Montreal”: Dec 18, 2026 to Dec 27, 2026"
    assert found.model_summary == "Add a trip: Dec 18, 2026 to Dec 27, 2026"
    assert found.preview["rows"] == [
        ["Trip", "Montreal"],
        ["First day", "Dec 18, 2026"],
        ["Last day", "Dec 27, 2026"],
        ["Days", "10"],
        ["Left out of forecasts", "$300.00 (1 expense so far)"],
    ]
    proposal = propose(alice, "add_trip", arguments)
    proposals.confirm(alice, proposal)
    trip = Trip.objects.get(user=alice)
    assert (trip.name, trip.start_date, trip.end_date) == (
        "Montreal",
        date(2026, 12, 18),
        date(2026, 12, 27),
    )
    audited("planning.trip", proposal, "create")


def test_a_past_trip_is_fine_and_an_overlap_is_noted(alice):
    make_trip(alice)
    arguments = {"name": "Quebec City", "start_date": "2026-10-08", "end_date": "2026-10-12"}
    found = proposals.draft(alice, "add_trip", arguments, today=TODAY)
    assert dict(found.preview["rows"])["Left out of forecasts"].startswith("Nothing yet")
    assert any("overlaps another trip" in note for note in found.preview["notes"])


@pytest.mark.parametrize(
    "arguments, message",
    [
        ({"start_date": "2026-01-01", "end_date": "2026-06-01"}, "at most 90 days"),
        ({"start_date": "2026-06-10", "end_date": "2026-06-01"}, "can't be before"),
        ({"start_date": "June", "end_date": "2026-06-01"}, "start_date"),
        ({"name": "Card 4519 0300 1234 5678"}, "looks like it holds"),
    ],
)
def test_add_trip_refuses_bad_dates_and_numbers(alice, arguments, message):
    call = {"name": "Lisbon", "start_date": "2026-06-01", "end_date": "2026-06-09", **arguments}
    with pytest.raises(proposals.ProposalError, match=message):
        proposals.draft(alice, "add_trip", call)


def test_tweaking_a_new_trip_changes_its_dates(alice):
    proposal = propose(
        alice, "add_trip", {"name": "Lisbon", "start_date": "2027-06-01", "end_date": "2027-06-09"}
    )
    form = proposals.tweak_form(
        proposal, {"name": "Lisbon", "start_date": "2027-06-02", "end_date": "2027-06-12"}
    )
    assert form.is_valid(), form.errors
    proposals.tweak(alice, proposal, form)
    proposals.confirm(alice, proposal)
    assert Trip.objects.get(user=alice).end_date == date(2027, 6, 12)


# --- update_trip ---


def test_update_trip_by_ref_never_tells_the_model_the_name(alice):
    trip = make_trip(alice)
    add_row(alice, make_account(alice), "Bistro", "-60.00", date(2026, 10, 11))
    arguments = {"ref": refs.ref(trip), "start_date": "2026-10-04", "end_date": "2026-10-11"}
    validate(proposals.KINDS["update_trip"].tool()["parameters"], arguments)
    found = proposals.draft(alice, "update_trip", arguments, today=TODAY)
    assert found.summary.startswith(f"Change the trip “{NAME}”: first day Oct 4, 2026")
    assert found.model_summary == (
        f"Change trip {refs.ref(trip)}: first day Oct 4, 2026 (was Oct 3, 2026) and last day "
        "Oct 11, 2026 (was Oct 10, 2026)"
    )
    assert dict(found.preview["rows"])["Left out of forecasts"] == (
        "$60.00 (1 expense so far) (now $0.00)"
    )
    assert "Montreal" not in told(found) and "Priya" not in told(found)
    proposal = propose(alice, "update_trip", arguments)
    proposals.confirm(alice, proposal)
    trip.refresh_from_db()
    assert (trip.start_date, trip.end_date, trip.name) == (
        date(2026, 10, 4),
        date(2026, 10, 11),
        NAME,
    )
    audited("planning.trip", proposal, "update")


def test_update_trip_refuses_bad_refs_other_users_and_no_change(alice, bob):
    with pytest.raises(proposals.ProposalError, match="get_trips"):
        proposals.draft(alice, "update_trip", {"ref": "trip-nope", "name": "x"})
    theirs = make_trip(bob)
    with pytest.raises(proposals.ProposalError, match="get_trips"):
        proposals.draft(alice, "update_trip", {"ref": refs.ref(theirs), "name": "Mine"})
    mine = make_trip(alice)
    with pytest.raises(proposals.ProposalError, match="Give a new name"):
        proposals.draft(alice, "update_trip", {"ref": refs.ref(mine)})
    with pytest.raises(proposals.ProposalError, match="at most 90 days"):
        proposals.draft(alice, "update_trip", {"ref": refs.ref(mine), "end_date": "2027-03-01"})


def test_the_same_trip_twice_in_one_answer_is_refused(alice):
    ref = refs.ref(make_trip(alice))
    first = proposals.draft(alice, "update_trip", {"ref": ref, "name": "Montreal"})
    with pytest.raises(proposals.ProposalError, match="already proposed"):
        proposals.draft(alice, "update_trip", {"ref": ref, "end_date": "2026-10-11"}, [first])


# --- set_transaction_one_off ---


def test_mark_a_purchase_one_off_and_back(alice):
    row = add_row(alice, make_account(alice), "Best Buy", "-1200.00", date(2026, 10, 12))
    arguments = {"refs": [refs.ref(row)], "one_off": "yes"}
    validate(proposals.KINDS["set_transaction_one_off"].tool()["parameters"], arguments)
    found = proposals.draft(alice, "set_transaction_one_off", arguments)
    assert found.summary == "Mark 1 transaction always one-off"
    preview = dict(found.preview["rows"])
    assert preview["Oct 12, 2026 · Best Buy · -$1,200.00 CAD"] == "now not one-off"
    proposal = propose(alice, "set_transaction_one_off", arguments)
    proposals.confirm(alice, proposal)
    row.refresh_from_db()
    assert (row.one_off, row.amount, row.date) == ("yes", Decimal("-1200.00"), date(2026, 10, 12))
    audited("transactions.transaction", proposal, "update")
    back = proposals.draft(alice, "set_transaction_one_off", {**arguments, "one_off": "auto"})
    assert back.summary == "Put 1 transaction back on the automatic one-off rule"
    assert dict(back.preview["rows"])["Oct 12, 2026 · Best Buy · -$1,200.00 CAD"] == (
        "now one-off (marked by you)"
    )


def test_a_trips_row_says_trip_never_the_trips_name(alice):
    make_trip(alice)
    row = add_row(alice, make_account(alice), "Hotel", "-300.00", date(2026, 10, 5))
    found = proposals.draft(
        alice, "set_transaction_one_off", {"refs": [refs.ref(row)], "one_off": "no"}
    )
    assert found.summary == "Mark 1 transaction never one-off"
    assert dict(found.preview["rows"])["Oct 5, 2026 · Hotel · -$300.00 CAD"] == "now one-off (trip)"
    assert "Montreal" not in told(found) and "Priya" not in told(found)


def test_one_off_refuses_income_bad_refs_and_no_change(alice, bob):
    account = make_account(alice)
    pay = add_row(alice, account, "Payroll", "900.00", date(2026, 10, 1), kind="income")
    with pytest.raises(proposals.ProposalError, match="Only expenses"):
        proposals.draft(
            alice, "set_transaction_one_off", {"refs": [refs.ref(pay)], "one_off": "yes"}
        )
    theirs = add_row(bob, make_account(bob), "Shop", "-5.00", date(2026, 10, 1))
    with pytest.raises(proposals.ProposalError, match="find_transactions"):
        proposals.draft(
            alice, "set_transaction_one_off", {"refs": [refs.ref(theirs)], "one_off": "yes"}
        )
    row = add_row(alice, account, "Shop", "-5.00", date(2026, 10, 1))
    with pytest.raises(proposals.ProposalError, match="already automatic"):
        proposals.draft(
            alice, "set_transaction_one_off", {"refs": [refs.ref(row)], "one_off": "auto"}
        )


def test_tweaking_a_one_off_choice(alice):
    row = add_row(alice, make_account(alice), "Best Buy", "-1200.00", date(2026, 10, 12))
    proposal = propose(
        alice, "set_transaction_one_off", {"refs": [refs.ref(row)], "one_off": "yes"}
    )
    form = proposals.tweak_form(proposal, {"one_off": "no"})
    assert form.is_valid(), form.errors
    proposals.tweak(alice, proposal, form)
    proposals.confirm(alice, proposal)
    row.refresh_from_db()
    assert row.one_off == "no"


# --- delete_item with a trip's ref ---


def test_delete_a_trip_keeps_its_expenses(alice):
    trip = make_trip(alice)
    row = add_row(alice, make_account(alice), "Hotel", "-300.00", date(2026, 10, 5))
    found = proposals.draft(alice, "delete_item", {"ref": refs.ref(trip)})
    assert found.summary == f"Delete the trip “{NAME}”"
    assert found.model_summary == f"Delete the trip {refs.ref(trip)}"
    assert dict(found.preview["rows"]) == {
        "Dates": "Oct 3, 2026 to Oct 10, 2026",
        "Left out of forecasts now": "$300.00",
    }
    assert "Montreal" not in told(found)
    proposal = propose(alice, "delete_item", {"ref": refs.ref(trip)})
    proposals.confirm(alice, proposal)
    assert not Trip.objects.filter(pk=trip.pk).exists()
    assert Transaction.objects.filter(pk=row.pk).exists()
    audited("planning.trip", proposal, "delete")


# --- In a chat turn ---


@pytest.fixture
def ready(alice):
    make_key(alice)
    make_settings(alice, enabled=True)
    return alice


def test_a_chat_turn_reads_trips_then_changes_one(ready, fake_llm):
    trip = make_trip(ready)
    ref = refs.ref(trip)
    fake_llm.replies = [
        reply(tool_calls=[RawToolCall("c1", "get_trips", "{}")]),
        reply(
            tool_calls=[
                RawToolCall("c2", "update_trip", json.dumps({"ref": ref, "end_date": "2026-10-12"}))
            ]
        ),
        reply("Proposed. Confirm it below."),
    ]
    turn = chat.ask(
        ready, None, "The Montreal trip ran to October 12", TimeBudget(200), today=TODAY
    )
    assert [p.tool for p in turn.proposals] == ["update_trip"]
    assert "update_trip" in [t["name"] for t in fake_llm.calls[0][3].tools]
    sent = json.dumps([m for call in fake_llm.calls for m in call[3].messages[1:]])
    assert ref in sent and NAME in sent and str(trip.pk) not in sent
