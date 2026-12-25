"""AI proposals: strict tools, Django validation, Python-computed previews, and confirm, reject
and tweak applying through services in one transaction, audited as the AI."""

import json
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.apps import apps as django_apps
from django.core.exceptions import ValidationError
from django.db import connection
from django.utils import timezone

from apps.ai import chat, kinds, proposals
from apps.ai.kinds import base
from apps.ai.models import AIProposal, ProposalBundle, ProposalStatus, ProposalVerb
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
BUDGET = {"category": "Dining", "amount": "250", "period": "monthly"}


def propose(user, name, arguments):
    """A saved pending proposal, as a chat turn would leave it."""
    [saved] = proposals.save(user, None, None, [proposals.draft(user, name, arguments)])
    return saved


def dining(user):
    return Category.objects.get(user=user, name="Dining")


# --- The tools ---


def test_tools_are_strict_and_named_by_their_verb():
    assert set(proposals.KINDS) == {
        "add_income_period",
        "add_recurring_expense",
        "update_plan_item",
        "end_plan_item",
        "add_detected_expense",
        "set_category_budget",
        "add_goal",
        "update_goal",
        "add_term",
        "update_term",
        "set_term_mode",
        "set_tuition_year",
        "set_contribution_room",
        "set_fhsa_details",
        "add_fund",
        "add_account",
        "update_account",
        "end_account",
        "set_account_balance",
        "add_category",
        "update_category",
        "end_category",
        "add_transaction",
        "set_transaction_category",
        "set_own_account_matches",
        "set_merchant_label",
        "add_trip",
        "update_trip",
        "set_transaction_one_off",
        "delete_item",
        "delete_merchant_label",
        "delete_room_or_tuition",
    }
    assert proposals.TOOLS == [kind.tool() for kind in proposals.KINDS.values()]
    for tool in proposals.TOOLS:
        kind = proposals.KINDS[tool["name"]]
        assert kind.verb in kinds.VERBS
        assert tool["name"].startswith(f"{kind.verb}_")
        assert tool["parameters"]["additionalProperties"] is False
        properties = tool["parameters"]["properties"]
        # Every argument is a stored field (a ref resolves to the row it names, a
        # "<field>_ref" to that field's row and "refs" to a list of rows).
        names = {name.removesuffix("_ref") for name in properties} - {"ref", "refs"}
        assert names <= set(kind.fields)
        if "refs" in properties:
            assert any(f in base.OBJECT_LISTS for f in kind.fields.values())
        # Money is text, never a JSON number (a float).
        for name, kind_of_field in kind.fields.items():
            if kind_of_field == "money" and name in properties:
                assert properties[name]["type"] == "string"
    validate(proposals.KINDS["add_income_period"].tool()["parameters"], COOP)
    validate(proposals.KINDS["add_recurring_expense"].tool()["parameters"], RENT)


def test_the_verbs_are_the_proposal_verbs():
    assert set(kinds.VERBS) == set(ProposalVerb.values)


def test_no_tool_moves_money():
    for name in proposals.KINDS:
        words = set(name.split("_"))
        assert not words & set(kinds.MONEY_MOVING_WORDS), name
    # "fund" is a word for sinking funds, not for moving money: allowed in tool names.
    assert "fund" not in kinds.MONEY_MOVING_WORDS


def test_no_kind_writes_what_the_ai_may_never_reach():
    for label in kinds.NEVER_AVAILABLE:
        django_apps.get_model(label)  # each entry names a real model
    for area in (
        "plaid_sync.PlaidCredentials",
        "plaid_sync.PlaidItem",
        "ai.LLMCredential",
        "ai.AISettings",
        "users.User",
        "users.Invite",
        "mfa.Authenticator",
        "core.AuditEvent",
        "imports.ImportBatch",
        "imports.ColumnMapping",
    ):
        assert area in kinds.NEVER_AVAILABLE
    for kind in proposals.KINDS.values():
        assert kind.writes, kind.name
        for model in kind.writes:
            assert model._meta.label not in kinds.NEVER_AVAILABLE, kind.name
        for word in ("plaid", "key", "token", "cap", "invite", "import", "export", "audit"):
            assert word not in kind.name.split("_"), kind.name


def test_confirm_refuses_a_write_outside_the_kinds_own_models(alice, monkeypatch):
    kind = proposals.KINDS["add_income_period"]
    monkeypatch.setattr(type(kind), "writes", (RecurringExpense,))
    proposal = proposals.save(alice, None, None, [proposals.draft(alice, kind.name, COOP)])[0]
    with pytest.raises(ValidationError, match="tried to change something it can't"):
        proposals.confirm(alice, proposal)
    assert not IncomePeriod.objects.exists()
    proposal.refresh_from_db()
    assert proposal.status == ProposalStatus.PENDING


def test_a_saved_proposal_keeps_its_verb(alice):
    drafts = [
        proposals.draft(alice, "add_income_period", COOP),
        proposals.draft(alice, "set_category_budget", BUDGET),
    ]
    saved = proposals.save(alice, None, None, drafts)
    assert [p.verb for p in saved] == [ProposalVerb.ADD, ProposalVerb.SET]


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
    with pytest.raises(proposals.AlreadyDone, match="already confirmed"):
        proposals.confirm(alice, proposal)
    with pytest.raises(ValidationError, match="already confirmed") as error:
        proposals.reject(alice, proposal)
    assert not isinstance(error.value, proposals.AlreadyDone)  # they wanted something else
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
    with pytest.raises(ValidationError, match="so it has expired"):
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


# --- Bundles: one answer's proposals, decided together, with the effect on savings ---


def bundle_of(user, *calls, today=TODAY):
    drafts = []
    for name, arguments in calls:
        drafts.append(proposals.draft(user, name, arguments, drafts))
    return proposals.save(user, None, None, drafts, today)


def coop_net(user):
    """What the monthly plan counts for one $10,000 co-op payment in 2027."""
    from apps.planning.plan import Planner

    coop = proposals.KINDS["add_income_period"]
    obj = coop.check(user, coop.parse(user, COOP))
    return Planner(user, [obj]).net_pay.net_of(Decimal("10000.00"), 2027)


def test_an_answers_proposals_are_one_bundle_with_the_savings_effect(alice):
    saved = bundle_of(alice, ("add_income_period", COOP), ("add_recurring_expense", RENT))
    assert len({p.bundle_id for p in saved}) == 1
    bundle = saved[0].bundle
    effect = bundle.effect_data
    net = coop_net(alice)
    rows = dict(effect["rows"])
    # Oct 2026 to Sep 2027: four co-op payments (Jan-Apr), four rent payments (Jan-Apr 1).
    change = 4 * (net - Decimal("795.00"))
    assert rows["Change over 12 months"] == proposals.signed(change)
    assert rows["Change a month"] == proposals.signed((change / 12).quantize(Decimal("0.01")))
    assert rows["Projected savings a month"].startswith("$0.00 now, ")
    assert "(average, Oct 2026 to Sep 2027)" in rows["Projected savings a month"]
    assert [m[0] for m in effect["months"]] == ["Jan 2027", "Feb 2027", "Mar 2027", "Apr 2027"]
    assert effect["months"][0] == [
        "Jan 2027",
        "$0.00",
        proposals.cad(net - Decimal("795.00")),
        proposals.signed(net - Decimal("795.00")),
    ]
    assert proposals.EFFECT_NOTE in effect["notes"]
    assert "Other months don't change." in effect["notes"]
    assert not IncomePeriod.objects.exists() and not RecurringExpense.objects.exists()


def test_money_formats_signs():
    assert proposals.cad(Decimal("-795")) == "-$795.00"
    assert proposals.signed(Decimal("1234.5")) == "+$1,234.50"
    assert proposals.signed(Decimal("-1")) == "-$1.00"
    assert proposals.signed(Decimal("0")) == "$0.00"


def test_one_budget_per_category_in_a_bundle(alice):
    budget = {"category": "Dining", "amount": "250", "period": "monthly"}
    first = proposals.draft(alice, "set_category_budget", budget)
    with pytest.raises(proposals.ProposalError, match="already proposed a Dining budget"):
        proposals.draft(alice, "set_category_budget", budget, [first])


def test_a_lower_budget_shows_as_more_savings(alice):
    Budget.objects.create(
        user=alice, category=dining(alice), amount="400.00", start_date="2026-01-01"
    )
    [saved] = bundle_of(
        alice, ("set_category_budget", {"category": "Dining", "amount": "300", "period": "monthly"})
    )
    rows = dict(saved.bundle.effect_data["rows"])
    assert rows["Change a month"] == "+$100.00"
    assert rows["Change over 12 months"] == "+$1,200.00"
    assert saved.bundle.effect_data["months"] == [
        [f"{m:%b %Y}", "-$400.00", "-$300.00", "+$100.00"]
        for m in (date(2026, 10, 1) + timedelta(days=31 * i) for i in range(12))
    ]


def test_confirm_all_applies_every_pending_one_in_one_transaction(alice):
    saved = bundle_of(alice, ("add_income_period", COOP), ("add_recurring_expense", RENT))
    bundle = saved[0].bundle
    done = proposals.confirm_bundle(alice, bundle)
    assert [p.tool for p in done] == ["add_income_period", "add_recurring_expense"]
    assert IncomePeriod.objects.get().source == "ai"
    assert RecurringExpense.objects.get().source == "ai"
    assert {p.status for p in AIProposal.objects.all()} == {ProposalStatus.CONFIRMED}
    events = AuditEvent.objects.filter(actor_type="ai")
    assert {e.proposal_id for e in events} == {p.pk for p in saved}
    bundle.refresh_from_db()
    assert bundle.effect_data["months"]  # stored as confirmed
    with pytest.raises(proposals.AlreadyDone, match="already confirmed this"):
        proposals.confirm_bundle(alice, bundle)


def test_confirm_all_is_all_or_nothing(alice, monkeypatch):
    saved = bundle_of(alice, ("add_income_period", COOP), ("add_recurring_expense", RENT))

    def fail(actor, **fields):
        raise ValidationError("Something went wrong.")

    monkeypatch.setattr(planning_services, "create_expense", fail)
    with pytest.raises(ValidationError, match="“Add the expense “Rent”: .*Something went wrong"):
        proposals.confirm_bundle(alice, saved[0].bundle)
    assert not IncomePeriod.objects.exists()
    assert not AuditEvent.objects.filter(actor_type="ai").exists()
    assert {p.status for p in AIProposal.objects.all()} == {ProposalStatus.PENDING}


def test_a_left_out_one_drops_from_the_live_effect(alice):
    saved = bundle_of(alice, ("add_income_period", COOP), ("add_recurring_expense", RENT))
    proposals.reject(alice, saved[1])
    bundle = proposals.present_bundle(saved[0].bundle, TODAY)
    assert (bundle.pending, bundle.problems, bundle.effect_is_live) == (1, 0, True)
    change = 4 * coop_net(alice)
    assert dict(bundle.shown_effect["rows"])["Change over 12 months"] == proposals.signed(change)
    proposals.confirm_bundle(alice, bundle)
    assert IncomePeriod.objects.exists() and not RecurringExpense.objects.exists()
    stored = ProposalBundle.objects.get()
    assert "with this change" in stored.effect_data["rows"][0][1]
    bundle = proposals.present_bundle(stored, TODAY)
    assert (bundle.pending, bundle.effect_is_live) == (0, False)
    assert bundle.shown_effect == stored.effect_data


def test_a_problem_is_left_out_of_the_effect_and_blocks_confirm_all(alice):
    saved = bundle_of(alice, ("add_recurring_expense", RENT), ("add_income_period", COOP))
    Category.objects.get(user=alice, name="Rent").delete()
    bundle = proposals.present_bundle(saved[0].bundle, TODAY)
    assert (bundle.pending, bundle.problems) == (2, 1)
    assert dict(bundle.shown_effect["rows"])["Change over 12 months"] == proposals.signed(
        4 * coop_net(alice)
    )
    with pytest.raises(ValidationError, match="no longer exists"):
        proposals.confirm_bundle(alice, bundle)
    assert not IncomePeriod.objects.exists()


def test_reject_all_and_nobody_else_decides(alice, bob):
    saved = bundle_of(alice, ("add_income_period", COOP), ("add_recurring_expense", RENT))
    bundle = saved[0].bundle
    with pytest.raises(ValidationError, match="isn't yours"):
        proposals.confirm_bundle(bob, bundle)
    with pytest.raises(ValidationError, match="isn't yours"):
        proposals.reject_bundle(bob, bundle)
    proposals.reject_bundle(alice, bundle)
    assert {p.status for p in AIProposal.objects.all()} == {ProposalStatus.REJECTED}
    assert not IncomePeriod.objects.exists() and not RecurringExpense.objects.exists()


def test_a_chat_turn_bundles_its_proposals_and_tells_the_model_the_effect(ready, fake_llm):
    fake_llm.replies = [
        reply(
            tool_calls=[
                RawToolCall("c1", "add_income_period", json.dumps(COOP)),
                RawToolCall("c2", "add_recurring_expense", json.dumps(RENT)),
            ]
        ),
        reply("Proposed both. Confirm them below."),
    ]
    turn = ask(ready, "New co-op Jan-April $10k/month pre-tax + $795 rent until April")
    assert len(turn.proposals) == 2
    [bundle] = {p.bundle for p in turn.proposals}
    assert (bundle.message, bundle.conversation) == (turn.answer, turn.conversation)
    messages = fake_llm.calls[1][3].messages
    first, second = (json.loads(m["content"]) for m in messages[-2:])
    assert first["bundle"] == [turn.proposals[0].summary]
    assert second["bundle"] == [p.summary for p in turn.proposals]
    assert second["effect_on_projected_monthly_savings"] == {
        "rows": bundle.effect_data["rows"],
        "months_changed": bundle.effect_data["months"],
    }
    assert set(second["preview"]) == {"rows", "notes"}
    system = fake_llm.calls[0][3].messages[0]["content"]
    assert "one bundle" in system


def test_a_chat_draft_that_is_already_over_is_refused(alice):
    past = {**COOP, "start_date": "2026-01-01", "end_date": "2026-04-30"}
    proposals.draft(alice, "add_income_period", past)  # outside a chat turn: no date check
    with pytest.raises(proposals.ProposalError) as error:
        proposals.draft(alice, "add_income_period", past, today=TODAY)
    assert error.value.message.startswith(
        "Those dates are over: today is 2026-10-24. The next time they come is 2027-01-01 to "
        "2027-04-30"
    )
    once = {**RENT, "frequency": "once", "start_date": "2026-10-01", "end_date": ""}
    with pytest.raises(proposals.ProposalError, match="dates are over"):
        proposals.draft(alice, "add_recurring_expense", once, today=TODAY)
    proposals.draft(alice, "add_income_period", COOP, today=TODAY)
    open_ended = {**RENT, "start_date": "2026-01-01", "end_date": ""}
    proposals.draft(alice, "add_recurring_expense", open_ended, today=TODAY)


# --- What a budget saves ---


def eats_out(user):
    """Dining at $510, $520 (plus a $640 one-off it marked) and $530 from July to September:
    $520.00 a month on TODAY."""
    from apps.banking import services as banking
    from apps.transactions import services as transactions

    actor = Actor.for_user(user)
    where = banking.create_account(
        actor,
        user=user,
        name="Everyday",
        type="chequing",
        opening_balance=Decimal("100.00"),
        balance_date=date(2026, 10, 1),
    )
    for amount, day in [
        ("-260.00", date(2026, 7, 3)),
        ("-250.00", date(2026, 7, 20)),
        ("-270.00", date(2026, 8, 5)),
        ("-640.00", date(2026, 8, 15)),
        ("-250.00", date(2026, 8, 22)),
        ("-280.00", date(2026, 9, 4)),
        ("-250.00", date(2026, 9, 27)),
    ]:
        row = transactions.create_transaction(
            actor,
            account=where,
            merchant_name=f"Diner {day:%m%d}",
            amount=Decimal(amount),
            date=day,
            category=dining(user),
        )
        if amount == "-640.00":
            transactions.set_one_off(actor, row, "yes")
    return user


EATING_OUT = {"category": "Dining", "amount": "300", "period": "monthly"}


def test_a_budget_preview_says_what_it_saves_against_recent_spending(alice):
    eats_out(alice)
    found = proposals.draft(alice, "set_category_budget", EATING_OUT, today=TODAY)
    rows = dict(found.preview["rows"])
    assert (
        rows["Recent spending"] == "$520.00 a month (average, Jul to Sep 2026, one-offs left out)"
    )
    assert rows["Saves"] == "$220.00 a month, $2,640.00 a year"
    assert found.preview["notes"] == [
        "The average leaves out $640.00 of one-off Dining spending (1 marked by you).",
        "Saves compares the budget with recent spending; the effect on projected savings "
        "compares it with the monthly plan.",
    ]
    told = found.tool_result()["preview"]
    assert ["Saves", "$220.00 a month, $2,640.00 a year"] in told["rows"]
    effect = proposals.bundle_result(alice, [found], TODAY)["effect_on_projected_monthly_savings"]
    # The plan's effect is against the plan, which had no Dining budget: it costs, not saves.
    assert dict(effect["rows"])["Change a month"].startswith("-$")


def test_a_weekly_budget_above_recent_spending_saves_nothing(alice):
    eats_out(alice)
    found = proposals.draft(
        alice,
        "set_category_budget",
        {"category": "Dining", "amount": "150", "period": "weekly"},
        today=TODAY,
    )
    rows = dict(found.preview["rows"])
    assert rows["Saves"] == "Nothing: it's $131.79 a month more than you've been spending"
    assert "$150.00 weekly is $651.79 in an average month." in found.preview["notes"]


def test_a_budget_without_spending_history_says_so(alice):
    found = proposals.draft(alice, "set_category_budget", EATING_OUT, today=TODAY)
    rows = dict(found.preview["rows"])
    assert rows["Recent spending"] == "No full month of spending yet"
    assert "Saves" not in rows and found.preview["notes"] == []


def test_a_saved_budget_proposal_keeps_its_savings_rows(alice):
    eats_out(alice)
    saved = propose(alice, "set_category_budget", EATING_OUT)
    assert "Saves" in dict(saved.preview_data["rows"])
    _, _, preview = proposals.review(saved)
    assert "Saves" in dict(preview["rows"])


def test_the_chat_answer_quoting_the_savings_is_verified(ready, fake_llm):
    eats_out(ready)
    fake_llm.replies = [
        reply(tool_calls=[RawToolCall("c1", "set_category_budget", json.dumps(EATING_OUT))]),
        reply(
            "You've spent $520.00 a month on Dining, not counting $640.00 of one-offs. At "
            "$300.00 that saves $220.00 a month, $2,640.00 a year. Confirm it below."
        ),
    ]
    turn = ask(ready, "Only spend $300 a month on eating out. What does that save?")
    assert [p.tool for p in turn.proposals] == ["set_category_budget"]
    assert turn.answer.unverified_numbers == []
    told = json.loads(fake_llm.calls[1][3].messages[-1]["content"])
    assert ["Saves", "$220.00 a month, $2,640.00 a year"] in told["preview"]["rows"]
    assert told["effect_on_projected_monthly_savings"]["rows"]
