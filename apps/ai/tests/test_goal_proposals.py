"""The goal propose tools: add_goal (a savings goal from what the user typed, scanner-checked)
and update_goal (a new target or date for a goal named only by its opaque ref), with
Python previews, the savings effect through the monthly plan, tweak (linking an account) and
confirm through the services, audited as the AI."""

import json
from datetime import date
from decimal import Decimal

import pytest

from apps.ai import chat, proposals, refs
from apps.ai.providers import RawToolCall
from apps.ai.schema import validate
from apps.banking.models import Account
from apps.budgets.models import FundKind, SinkingFund
from apps.core.models import AuditEvent
from apps.core.timebudget import TimeBudget
from apps.transactions.models import Category

from .conftest import reply

pytestmark = pytest.mark.django_db

TODAY = date(2026, 10, 24)

CAR = {
    "name": "Car",
    "target_amount": "10000",
    "target_date": "2027-08-31",
    "start_date": "2026-10-01",
    "starting_amount": "1,000.00",
}


@pytest.fixture(autouse=True)
def today(monkeypatch):
    monkeypatch.setattr("django.utils.timezone.localdate", lambda *args: TODAY)
    return TODAY


def make_goal(user, **fields):
    values = {
        "name": "Jordan's car",
        "target_amount": "10000.00",
        "start_date": date(2026, 10, 1),
        "target_date": date(2027, 8, 31),
        "starting_amount": "1000.00",
        **fields,
    }
    return SinkingFund.objects.create(user=user, kind=FundKind.GOAL, **values)


def propose(user, name, arguments):
    [saved] = proposals.save(user, None, None, [proposals.draft(user, name, arguments)])
    return saved


# --- add_goal ---


def test_the_goal_tools_take_no_account_or_name_to_update():
    add = proposals.KINDS["add_goal"].tool()["parameters"]
    update = proposals.KINDS["update_goal"].tool()["parameters"]
    validate(add, CAR)
    validate(add, {"name": "Car", "target_amount": "10000.00", "target_date": "2027-08-31"})
    validate(update, {"ref": "goal-abcdefgh", "target_date": "2027-12-31"})
    assert "account" not in add["properties"] and "frequency" not in add["properties"]
    assert set(update["properties"]) == {"ref", "target_amount", "target_date"}


def test_an_add_goal_draft_has_a_python_preview(alice):
    found = proposals.draft(alice, "add_goal", CAR)
    assert found.values["target_amount"] == Decimal("10000.00")
    assert found.values["starting_amount"] == Decimal("1000.00")
    assert found.summary == "Add the goal “Car”: $10,000.00 by Aug 31, 2027"
    rows = dict(found.preview["rows"])
    assert rows["Target"] == "$10,000.00" and rows["Already saved"] == "$1,000.00"
    assert rows["Saving from"] == "Oct 1, 2026"
    # ($10,000 - $1,000) over October to August (11 months) and 46 Monday weeks, rounded up.
    assert rows["Per month"] == "$818.19 (11 months left)"
    assert rows["Per week"] == "$195.66 (46 weeks left)"
    assert found.obj.kind == FundKind.GOAL and found.obj.frequency == "once"
    assert not SinkingFund.objects.exists()


def test_a_goal_without_a_start_or_savings_starts_today_from_zero(alice):
    found = proposals.draft(
        alice, "add_goal", {"name": "Car", "target_amount": "10000", "target_date": "2027-08-31"}
    )
    assert found.values["start_date"] is None and found.values["starting_amount"] is None
    assert found.obj.starting_amount == Decimal("0.00")
    assert dict(found.preview["rows"])["Already saved"] == "$0.00"


def test_a_goal_that_starts_part_way_through_the_month_says_what_that_month_asks(alice):
    found = proposals.draft(
        alice, "add_goal", {"name": "Car", "target_amount": "1720", "target_date": "2027-03-31"}
    )
    # From Oct 24: 8 of October's 31 days, then five whole months.
    assert dict(found.preview["rows"])["Per month"] == "$327.12 (6 months left, $84.42 for October)"


def test_the_goal_counts_in_the_savings_effect(alice):
    found = proposals.draft(alice, "add_goal", CAR)
    effect = proposals.effect(alice, [found.obj], TODAY)
    rows = dict(effect["rows"])
    # $818.19 a month October to August, then nothing in September: -$9,000.09 over 12.
    assert rows["Change over 12 months"] == "-$9,000.09"
    assert rows["Change a month"] == "-$750.01"
    assert effect["months"][0] == ["Oct 2026", "$0.00", "-$818.19", "-$818.19"]
    assert len(effect["months"]) == 11 and "Other months don't change." in effect["notes"]
    assert "goals" in proposals.EFFECT_NOTE


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("Car 4519 0300 1234 5678", "long digit string"),
        ("Ask jordan@example.com", "email address"),
        ("Trip 416-555-0199", "phone number"),
    ],
)
def test_a_goal_name_is_scanner_checked(alice, name, kind):
    with pytest.raises(proposals.ProposalError) as error:
        proposals.draft(alice, "add_goal", {**CAR, "name": name})
    assert kind in error.value.message and name not in error.value.message


def test_a_chat_goal_already_past_its_date_is_refused(alice):
    past = {**CAR, "start_date": "", "target_date": "2026-08-31"}
    with pytest.raises(proposals.ProposalError) as error:
        proposals.draft(alice, "add_goal", past, today=TODAY)
    assert error.value.message.startswith(
        "That target date is over: today is 2026-10-24. The next time it comes is 2027-08-31"
    )
    proposals.draft(alice, "add_goal", CAR, today=TODAY)


def test_confirming_a_goal_creates_it_audited_as_the_ai(alice):
    proposal = propose(alice, "add_goal", CAR)
    proposals.confirm(alice, proposal)
    goal = SinkingFund.objects.get()
    assert (goal.user, goal.kind, goal.name, goal.target_amount, goal.frequency) == (
        alice,
        FundKind.GOAL,
        "Car",
        Decimal("10000.00"),
        "once",
    )
    assert goal.account is None and goal.starting_amount == Decimal("1000.00")
    created = AuditEvent.objects.get(object_type="budgets.sinkingfund")
    assert (created.actor_type, created.action, created.proposal) == ("ai", "create", proposal)
    proposal.refresh_from_db()
    assert proposal.applied == [
        {"type": "budgets.sinkingfund", "id": str(goal.pk), "action": "create"}
    ]


def test_tweak_can_link_one_of_my_accounts(alice, bob):
    savings = Account.objects.create(user=alice, name="Savings", type="savings")
    card = Account.objects.create(user=alice, name="Visa", type="credit_card")
    bobs = Account.objects.create(user=bob, name="Bob's", type="savings")
    proposal = propose(alice, "add_goal", CAR)
    form = proposals.tweak_form(proposal)
    assert "frequency" not in form.fields
    choices = {str(pk) for pk, _ in form.fields["account"].choices if pk}
    assert choices == {str(savings.pk)}
    data = {
        "name": "New car",
        "target_amount": "12000.00",
        "target_date": "2027-08-31",
        "start_date": "2026-10-01",
        "starting_amount": "0",
    }
    for account in (card, bobs):
        assert not proposals.tweak_form(proposal, {**data, "account": str(account.pk)}).is_valid()
    form = proposals.tweak_form(proposal, {**data, "account": str(savings.pk)})
    assert form.is_valid(), form.errors
    proposals.tweak(alice, proposal, form)
    proposal.refresh_from_db()
    assert proposal.tweaked and proposal.summary.startswith("Add the goal “New car”")
    rows = dict(proposal.preview_data["rows"])
    assert rows["Saved so far follows"] == "your linked account's balance"
    assert "Savings" not in json.dumps(proposal.preview_data)
    proposals.confirm(alice, proposal)
    goal = SinkingFund.objects.get()
    assert (goal.account, goal.target_amount, goal.kind) == (
        savings,
        Decimal("12000.00"),
        FundKind.GOAL,
    )


# --- update_goal ---


def test_update_goal_names_the_goal_by_its_ref_only(alice):
    goal = make_goal(alice)
    ref = refs.ref(goal)
    assert ref == refs.ref(SinkingFund.objects.get())  # stable
    assert ref.startswith("goal-") and len(ref) == 13 and not any(c.isdigit() for c in ref)
    found = proposals.draft(alice, "update_goal", {"ref": ref.upper(), "target_amount": "12000"})
    assert found.values["goal"] == goal
    assert found.summary == ("Change the goal “Jordan's car”: target $12,000.00 (was $10,000.00)")
    assert found.model_summary == f"Change goal {ref}: target $12,000.00 (was $10,000.00)"
    told = json.dumps(found.tool_result())
    assert "Jordan" not in told and str(goal.pk) not in told
    rows = dict(found.preview["rows"])
    assert rows["Target"] == "$12,000.00 (now $10,000.00)"
    assert rows["Target date"] == "Aug 31, 2027 (now Aug 31, 2027)"
    assert rows["Per month"] == "$1,000.00 (11 months left)"
    assert rows["Now"] == "$818.19 a month, $195.66 a week"
    bundle = proposals.bundle_result(alice, [found], TODAY)
    assert "Jordan" not in json.dumps(bundle)
    assert dict(bundle["effect_on_projected_monthly_savings"]["rows"])["Change a month"] == (
        "-$166.66"
    )


def test_update_goal_refuses_refs_that_are_not_my_active_goals_or_funds(alice, bob):
    bobs = make_goal(bob)
    archived = make_goal(alice, archived=True)
    archived_fund = SinkingFund.objects.create(
        user=alice, name="Old", target_amount="5", target_date=date(2027, 1, 31), archived=True
    )
    category = Category.objects.get(user=alice, name="Dining")
    for ref in ("goal-nope", "fund-nope", "", str(make_goal(alice).pk)):
        with pytest.raises(proposals.ProposalError, match="no goal or sinking fund with that"):
            proposals.draft(alice, "update_goal", {"ref": ref, "target_amount": "5"})
    for other in (bobs, archived, archived_fund, category):
        ref = refs.ref(other)
        with pytest.raises(proposals.ProposalError, match="no goal or sinking fund with that"):
            proposals.draft(alice, "update_goal", {"ref": ref, "target_amount": "5"})


def test_update_goal_changes_a_sinking_fund_by_its_ref(alice):
    fund = SinkingFund.objects.create(
        user=alice,
        name="Jordan's gifts",
        target_amount="500",
        start_date=date(2026, 10, 1),
        target_date=date(2026, 12, 15),
        frequency="yearly",
    )
    proposal = propose(alice, "update_goal", {"ref": refs.ref(fund), "target_amount": "600"})
    assert proposal.summary.startswith("Change the sinking fund “Jordan's gifts”: target $600.00")
    found = proposals.draft(alice, "update_goal", {"ref": refs.ref(fund), "target_amount": "600"})
    assert found.model_summary == f"Change fund {refs.ref(fund)}: target $600.00 (was $500.00)"
    assert "Sinking funds are a line" in found.preview["notes"][0]
    proposals.confirm(alice, proposal)
    fund.refresh_from_db()
    assert (fund.target_amount, fund.kind, fund.frequency) == (Decimal("600.00"), "fund", "yearly")


def test_update_goal_needs_a_change_and_once_per_bundle(alice):
    ref = refs.ref(make_goal(alice))
    with pytest.raises(proposals.ProposalError, match="Give a new target_amount"):
        proposals.draft(alice, "update_goal", {"ref": ref})
    first = proposals.draft(alice, "update_goal", {"ref": ref, "target_amount": "12000"})
    with pytest.raises(proposals.ProposalError, match="already proposed a change to this goal"):
        proposals.draft(alice, "update_goal", {"ref": ref, "target_date": "2027-12-31"}, [first])
    with pytest.raises(proposals.ProposalError, match="target date is over"):
        proposals.draft(
            alice, "update_goal", {"ref": ref, "target_date": "2026-01-31"}, today=TODAY
        )


def test_confirming_an_update_changes_only_target_and_date(alice):
    goal = make_goal(alice)
    ref = refs.ref(goal)
    proposal = propose(
        alice, "update_goal", {"ref": ref, "target_amount": "12000", "target_date": ""}
    )
    form = proposals.tweak_form(proposal, {"target_amount": "11000", "target_date": "2027-12-31"})
    assert set(form.fields) == {"target_amount", "target_date"}
    assert form.is_valid(), form.errors
    proposals.tweak(alice, proposal, form)
    proposals.confirm(alice, proposal)
    goal.refresh_from_db()
    assert (goal.target_amount, goal.target_date, goal.name, goal.starting_amount) == (
        Decimal("11000.00"),
        date(2027, 12, 31),
        "Jordan's car",
        Decimal("1000.00"),
    )
    updated = AuditEvent.objects.get(object_type="budgets.sinkingfund", action="update")
    assert (updated.actor_type, updated.proposal) == ("ai", proposal)


def test_an_archived_goal_can_no_longer_be_confirmed(alice):
    goal = make_goal(alice)
    proposal = propose(alice, "update_goal", {"ref": refs.ref(goal), "target_amount": "12000"})
    SinkingFund.objects.filter(pk=goal.pk).update(archived=True)
    assert proposals.present(proposal).problem == (
        "The goal or fund no longer exists or is archived."
    )


# --- In a chat turn ---


@pytest.fixture
def ready(alice):
    from .conftest import make_key, make_settings

    make_key(alice)
    make_settings(alice, enabled=True)
    return alice


def test_a_chat_turn_reads_goal_refs_then_proposes_an_update(ready, fake_llm):
    goal = make_goal(ready)
    ref = refs.ref(goal)
    fake_llm.replies = [
        reply(tool_calls=[RawToolCall("c1", "get_goals_and_funds", "{}")]),
        reply(
            tool_calls=[
                RawToolCall(
                    "c2", "update_goal", json.dumps({"ref": ref, "target_date": "2027-12-31"})
                ),
                RawToolCall(
                    "c3",
                    "add_goal",
                    json.dumps(
                        {
                            "name": "Emergency fund",
                            "target_amount": "3000.00",
                            "target_date": "2027-06-30",
                        }
                    ),
                ),
            ]
        ),
        reply("Proposed both. Confirm them below."),
    ]
    turn = chat.ask(ready, None, "Push my car goal to December", TimeBudget(200), today=TODAY)
    assert [p.tool for p in turn.proposals] == ["update_goal", "add_goal"]
    sent = json.dumps([m for call in fake_llm.calls for m in call[3].messages])
    assert "Jordan" not in sent and str(goal.pk) not in sent and ref in sent
    assert turn.proposals[0].summary.startswith("Change the goal “Jordan's car”")
