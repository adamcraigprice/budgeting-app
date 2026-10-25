"""AI proposals: strict tools, Django validation, Python-computed previews, and confirm, reject
and tweak applying through services in one transaction, audited as the AI."""

import json
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import connection
from django.utils import timezone

from apps.ai import chat, proposals
from apps.ai.models import AIProposal, ProposalStatus
from apps.ai.providers import RawToolCall
from apps.ai.schema import validate
from apps.budgets.models import Budget
from apps.core.audit import Actor
from apps.core.models import AuditEvent
from apps.core.timebudget import TimeBudget
from apps.planning import services as planning_services
from apps.planning.models import IncomePeriod, RecurringExpense
from apps.transactions.models import Category

from .conftest import reply

pytestmark = pytest.mark.django_db

TODAY = date(2026, 10, 24)

COOP = {
    "label": "Co-op at Shopify",
    "kind": "coop",
    "amount": "10000.00",
    "basis": "gross",
    "frequency": "monthly",
    "start_date": "2027-01-29",
    "end_date": "2027-04-30",
}
RENT = {
    "label": "Rent",
    "amount": "795",
    "frequency": "monthly",
    "start_date": "2027-01-01",
    "end_date": "2027-04-01",
    "category": "rent",
}


def propose(user, name, arguments):
    """A saved pending proposal, as a chat turn would leave it."""
    [saved] = proposals.save(user, None, None, [proposals.draft(user, name, arguments)])
    return saved


def dining(user):
    return Category.objects.get(user=user, name="Dining")


# --- The tools ---


def test_tools_are_strict_and_only_add_or_set():
    assert set(proposals.KINDS) == {
        "add_income_period",
        "add_recurring_expense",
        "set_category_budget",
    }
    for tool in proposals.TOOLS:
        assert tool["name"].startswith(("add_", "set_"))
        assert not any(word in tool["name"] for word in ("delete", "remove", "transfer", "pay"))
        assert tool["parameters"]["additionalProperties"] is False
        kind = proposals.KINDS[tool["name"]]
        assert set(tool["parameters"]["properties"]) <= set(kind.fields)
        # Money is text, never a JSON number (a float).
        assert tool["parameters"]["properties"]["amount"]["type"] == "string"
    validate(proposals.KINDS["add_income_period"].tool()["parameters"], COOP)
    validate(proposals.KINDS["add_recurring_expense"].tool()["parameters"], RENT)


def test_an_income_draft_has_a_python_preview(alice):
    found = proposals.draft(alice, "add_income_period", COOP)
    assert found.values["amount"] == Decimal("10000.00")
    assert found.summary == "Add income “Co-op at Shopify”: $10,000.00 gross, monthly"
    rows = dict(found.preview["rows"])
    assert rows["Each payment"] == "$10,000.00"
    assert rows["Amount is"] == "Gross (before tax)"
    assert rows["Until"] == "Apr 30, 2027"
    assert rows["In total"] == "$40,000.00 over 4 payments"
    assert found.preview["months"] == [
        ["Jan 2027", 1, "$10,000.00"],
        ["Feb 2027", 1, "$10,000.00"],
        ["Mar 2027", 1, "$10,000.00"],
        ["Apr 2027", 1, "$10,000.00"],
    ]
    assert "after estimated tax" in found.preview["notes"][0]
    assert found.tool_result()["status"].startswith("Proposed. Nothing has changed yet")
    assert not IncomePeriod.objects.exists()


def test_an_open_ended_preview_shows_the_first_year(alice):
    found = proposals.draft(
        alice,
        "add_income_period",
        {**COOP, "frequency": "biweekly", "amount": "1,500.50", "end_date": ""},
    )
    rows = dict(found.preview["rows"])
    assert rows["Until"] == "No end date"
    # Jan 29 to the end of December 2027, every 2 weeks; July and December have 3 paydays.
    assert rows["First 12 months"] == "$37,512.50 over 25 payments"
    assert [m[0] for m in found.preview["months"] if m[1] == 3] == ["Jul 2027", "Dec 2027"]


@pytest.mark.parametrize(
    "change, message",
    [
        ({"amount": "ten thousand"}, "Amounts are CAD as digits"),
        ({"amount": "-5"}, "Amounts are CAD as digits"),
        ({"amount": "0"}, "more than 0"),
        ({"amount": "12.345"}, "Amounts are CAD as digits"),
        ({"start_date": "January"}, "start_date must be a date"),
        ({"end_date": "2026-12-31"}, "end_date: The end date can't be before the start date."),
        ({"label": "Job 12345678"}, "label:"),
    ],
)
def test_bad_calls_are_rejected_not_guessed(alice, change, message):
    with pytest.raises(proposals.ProposalError, match=message):
        proposals.draft(alice, "add_income_period", {**COOP, **change})


def test_categories_are_the_users_own_by_name(alice, bob):
    found = proposals.draft(alice, "add_recurring_expense", RENT)
    assert found.values["category"].user == alice and found.values["category"].name == "Rent"
    Category.objects.create(user=bob, name="Bob's hobby")
    with pytest.raises(proposals.ProposalError) as error:
        proposals.draft(alice, "add_recurring_expense", {**RENT, "category": "Bob's hobby"})
    assert 'no expense category called "Bob\'s hobby"' in error.value.message
    assert "Dining" in error.value.message and "Bob's hobby, " not in error.value.message
    with pytest.raises(proposals.ProposalError, match="no expense category"):
        proposals.draft(alice, "add_recurring_expense", {**RENT, "category": "Pay"})


def test_an_expense_in_a_budgeted_category_says_so(alice):
    Budget.objects.create(user=alice, category=dining(alice), amount=Decimal("300.00"))
    found = proposals.draft(
        alice,
        "add_recurring_expense",
        {"label": "Meal kit", "amount": "60.00", "frequency": "weekly", "category": "Dining"}
        | {"start_date": "2026-11-02", "is_subscription": True},
    )
    assert "Counts inside your Dining budget" in found.preview["notes"][0]
    assert ["Subscription", "Yes"] in found.preview["rows"]


def test_unknown_tool(alice):
    with pytest.raises(proposals.ProposalError, match="Unknown tool"):
        proposals.draft(alice, "delete_everything", {})


# --- Confirm ---


def test_confirm_applies_through_services_audited_as_the_ai(alice):
    proposal = propose(alice, "add_income_period", COOP)
    assert proposal.status == ProposalStatus.PENDING
    with connection.cursor() as cursor:
        cursor.execute("SELECT args, summary, preview FROM ai_aiproposal")
        assert "Co-op" not in " ".join(cursor.fetchone())
    proposals.confirm(alice, proposal)

    income = IncomePeriod.objects.get()
    assert (income.user, income.label, income.amount, income.source) == (
        alice,
        "Co-op at Shopify",
        Decimal("10000.00"),
        "ai",
    )
    created = AuditEvent.objects.get(object_type="planning.incomeperiod")
    assert (created.actor_type, created.action, created.proposal) == ("ai", "create", proposal)
    proposal.refresh_from_db()
    assert proposal.status == ProposalStatus.CONFIRMED and proposal.decided_at
    assert proposal.applied == [
        {"type": "planning.incomeperiod", "id": str(income.pk), "action": "create"}
    ]
    decided = AuditEvent.objects.get(object_type="ai.aiproposal")
    assert (decided.actor_type, decided.action, decided.proposal) == ("user", "update", None)


def test_a_budget_is_created_or_changed(alice):
    new = propose(
        alice, "set_category_budget", {"category": "dining", "amount": "250", "period": "monthly"}
    )
    assert dict(new.preview_data["rows"])["Now"] == "No budget"
    proposals.confirm(alice, new)
    budget = Budget.objects.get()
    assert (budget.amount, budget.period, budget.start_date) == (
        Decimal("250.00"),
        "monthly",
        timezone.localdate(),
    )

    change = propose(
        alice, "set_category_budget", {"category": "Dining", "amount": "60", "period": "weekly"}
    )
    assert change.summary == "Set the Dining budget to $60.00 weekly"
    assert dict(change.preview_data["rows"])["Now"] == "$250.00 monthly"
    proposals.confirm(alice, change)
    budget.refresh_from_db()
    assert (budget.amount, budget.period) == (Decimal("60.00"), "weekly")
    change.refresh_from_db()
    assert change.applied[0]["action"] == "update"
    event = AuditEvent.objects.filter(object_type="budgets.budget", action="update").get()
    assert event.actor_type == "ai" and event.proposal == change
    assert event.changes["amount"] == {"old": "250.00", "new": "60.00"}


def test_a_proposal_is_decided_once(alice):
    proposal = propose(alice, "add_recurring_expense", RENT)
    proposals.confirm(alice, proposal)
    with pytest.raises(ValidationError, match="already confirmed"):
        proposals.confirm(alice, proposal)
    with pytest.raises(ValidationError, match="already confirmed"):
        proposals.reject(alice, proposal)
    assert RecurringExpense.objects.count() == 1


def test_reject_changes_nothing(alice):
    proposal = propose(alice, "add_recurring_expense", RENT)
    proposals.reject(alice, proposal)
    proposal.refresh_from_db()
    assert proposal.status == ProposalStatus.REJECTED and proposal.decided_at
    with pytest.raises(ValidationError, match="already rejected"):
        proposals.confirm(alice, proposal)
    assert not RecurringExpense.objects.exists()


def test_nobody_else_can_decide_it(alice, bob):
    proposal = propose(alice, "add_recurring_expense", RENT)
    with pytest.raises(ValidationError, match="isn't yours"):
        proposals.confirm(bob, proposal)
    with pytest.raises(ValidationError, match="isn't yours"):
        proposals.reject(bob, proposal)
    proposal.refresh_from_db()
    assert proposal.status == ProposalStatus.PENDING
    assert not RecurringExpense.objects.exists()


def test_confirm_is_one_transaction(alice, monkeypatch):
    proposal = propose(alice, "add_recurring_expense", RENT)

    original = planning_services.create_expense

    def create_then_fail(actor, **fields):
        original(actor, **fields)
        raise ValidationError("Something went wrong.")

    monkeypatch.setattr(planning_services, "create_expense", create_then_fail)
    with pytest.raises(ValidationError, match="Something went wrong"):
        proposals.confirm(alice, proposal)
    assert not RecurringExpense.objects.exists()
    assert not AuditEvent.objects.filter(actor_type="ai").exists()
    proposal.refresh_from_db()
    assert proposal.status == ProposalStatus.PENDING


def test_confirm_checks_todays_data(alice):
    category = Category.objects.create(user=alice, name="Storage")
    proposal = propose(alice, "add_recurring_expense", {**RENT, "category": "Storage"})
    category.delete()
    with pytest.raises(ValidationError, match="category no longer exists"):
        proposals.confirm(alice, proposal)
    proposals.present(proposal)
    assert proposal.problem == "Its category no longer exists."
    proposal.refresh_from_db()
    assert proposal.status == ProposalStatus.PENDING


def test_present_reviews_pending_ones_against_today(alice):
    proposal = propose(
        alice, "set_category_budget", {"category": "Dining", "amount": "250", "period": "monthly"}
    )
    Budget.objects.create(user=alice, category=dining(alice), amount=Decimal("400.00"))
    proposals.present(proposal)
    assert dict(proposal.shown_preview["rows"])["Now"] == "$400.00 monthly"
    assert proposal.problem == ""


def test_stale_proposals_expire(alice):
    proposal = propose(alice, "add_recurring_expense", RENT)
    AIProposal.objects.filter(pk=proposal.pk).update(
        created_at=timezone.now() - timedelta(days=proposals.EXPIRY_DAYS, minutes=1)
    )
    with pytest.raises(ValidationError, match="already expired"):
        proposals.confirm(alice, proposal)
    proposal.refresh_from_db()
    assert proposal.status == ProposalStatus.EXPIRED and proposal.decided_at
    assert not RecurringExpense.objects.exists()


# --- Tweak ---


def test_tweak_changes_the_values_and_keeps_it_pending(alice):
    proposal = propose(alice, "add_recurring_expense", RENT)
    form = proposals.tweak_form(proposal)
    assert form.initial["amount"] == Decimal("795.00") and form.initial["label"] == "Rent"
    data = {
        "label": "Rent and parking",
        "amount": "845.00",
        "frequency": "monthly",
        "start_date": "2027-01-01",
        "end_date": "2027-04-01",
        "category": str(form.initial["category"]),
        "merchant": "Landlord Inc",
    }
    form = proposals.tweak_form(proposal, data)
    assert form.is_valid(), form.errors
    proposals.tweak(alice, proposal, form)
    proposal.refresh_from_db()
    assert proposal.tweaked and proposal.status == ProposalStatus.PENDING
    assert proposal.summary == "Add the expense “Rent and parking”: $845.00 monthly"
    assert not RecurringExpense.objects.exists()
    proposals.confirm(alice, proposal)
    expense = RecurringExpense.objects.get()
    assert (expense.amount, expense.merchant, expense.source) == (
        Decimal("845.00"),
        "Landlord Inc",
        "ai",
    )


def test_tweaking_a_budget_keeps_its_category(alice):
    proposal = propose(
        alice, "set_category_budget", {"category": "Dining", "amount": "250", "period": "monthly"}
    )
    form = proposals.tweak_form(
        proposal, {"amount": "275.00", "period": "monthly", "start_date": "2026-11-01"}
    )
    assert "category" not in form.fields
    assert form.is_valid(), form.errors
    proposals.tweak(alice, proposal, form)
    proposals.confirm(alice, proposal)
    budget = Budget.objects.get()
    assert (budget.category, budget.amount, budget.start_date) == (
        dining(alice),
        Decimal("275.00"),
        date(2026, 11, 1),
    )


# --- In a chat turn ---


@pytest.fixture
def ready(alice):
    from .conftest import make_key, make_settings

    make_key(alice)
    make_settings(alice, enabled=True)
    return alice


def ask(user, text="I start a co-op in January"):
    return chat.ask(user, None, text, TimeBudget(200), today=TODAY)


def test_a_chat_turn_saves_its_proposals_with_the_answer(ready, fake_llm):
    fake_llm.replies = [
        reply(tool_calls=[RawToolCall("c1", "add_income_period", json.dumps(COOP))]),
        reply("I've proposed adding the co-op: $40,000.00 over 4 payments. Confirm it below."),
    ]
    turn = ask(ready)
    [proposal] = turn.proposals
    assert (proposal.tool, proposal.status, proposal.message, proposal.conversation) == (
        "add_income_period",
        ProposalStatus.PENDING,
        turn.answer,
        turn.conversation,
    )
    assert turn.answer.tools_used == [chat.PROPOSAL_LABEL]
    assert turn.answer.unverified_numbers == []
    second = fake_llm.calls[1][3].messages
    assert second[-1]["role"] == "tool" and "Nothing has changed yet" in second[-1]["content"]
    assert "propose" in fake_llm.calls[0][3].messages[0]["content"]
    assert not IncomePeriod.objects.exists()


def test_a_bad_proposal_goes_back_to_the_model(ready, fake_llm):
    fake_llm.replies = [
        reply(
            tool_calls=[
                RawToolCall("c1", "add_income_period", json.dumps({**COOP, "amount": "lots"}))
            ]
        ),
        reply("How much is each paycheque?"),
    ]
    turn = ask(ready)
    assert turn.proposals == [] and not AIProposal.objects.exists()
    error = json.loads(fake_llm.calls[1][3].messages[-1]["content"])
    assert "Amounts are CAD as digits" in error["error"]


def test_a_failed_turn_saves_no_proposals(ready, fake_llm):
    fake_llm.replies = [
        reply(tool_calls=[RawToolCall("c1", "add_income_period", json.dumps(COOP))]),
        reply(""),
    ]
    with pytest.raises(chat.ChatError):
        ask(ready)
    assert not AIProposal.objects.exists()


def test_a_turn_makes_at_most_max_proposals(ready, fake_llm, monkeypatch):
    monkeypatch.setattr(proposals, "MAX_PER_TURN", 1)
    rent = json.dumps(RENT)
    fake_llm.replies = [
        reply(
            tool_calls=[
                RawToolCall("c1", "add_recurring_expense", rent),
                RawToolCall("c2", "add_recurring_expense", rent),
            ]
        ),
        reply("Proposed."),
    ]
    turn = ask(ready)
    assert len(turn.proposals) == 1
    assert "At most 1 proposals" in fake_llm.calls[1][3].messages[-1]["content"]


def test_the_ai_actor_writes_only_for_its_user(alice, bob):
    proposal = propose(alice, "add_recurring_expense", RENT)
    with pytest.raises(Exception, match="another user's data"):
        planning_services.create_expense(
            Actor.ai(bob, proposal), user=alice, label="x", amount=Decimal("1.00")
        )
