"""The delete propose tools: delete_item (income, recurring expenses, budgets, goals and sinking
funds, terms and manual transactions, each by its ref), delete_merchant_label and
delete_room_or_tuition. Each preview says what goes with the row; a delete is shown in red, is
confirmed on its own and never by Confirm all; accounts and categories are only archived."""

import json
from datetime import date
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse

from apps.ai import chat, prompt_data, proposals, refs, toolsets
from apps.ai.models import AIProposal, ProposalStatus
from apps.ai.providers import RawToolCall
from apps.ai.schema import validate
from apps.banking.models import Account
from apps.budgets.models import Budget, FundAdjustment, FundKind, RolloverEntry, SinkingFund
from apps.budgets.periods import Period, Span
from apps.core.audit import Actor
from apps.core.models import AuditEvent
from apps.core.timebudget import TimeBudget
from apps.planning.models import (
    ContributionRoom,
    IncomePeriod,
    RecurringExpense,
    Term,
    TuitionYear,
)
from apps.planning.plan import compare
from apps.transactions import services as transaction_services
from apps.transactions.models import Category, MerchantLabel, Transaction

from .conftest import make_key, make_settings, reply

pytestmark = pytest.mark.django_db

TODAY = date(2026, 10, 24)
JANE_SENT = "[CW] INTERAC E-TRANSFER SENT JANE EXAMPLE"


@pytest.fixture(autouse=True)
def today(monkeypatch):
    monkeypatch.setattr("django.utils.timezone.localdate", lambda *args: TODAY)
    return TODAY


def propose(user, name, arguments):
    [saved] = proposals.save(user, None, None, [proposals.draft(user, name, arguments)])
    return saved


def delete(user, obj):
    return proposals.draft(user, "delete_item", {"ref": refs.ref(obj)}, today=TODAY)


def audited(model_label, proposal, action="delete"):
    event = AuditEvent.objects.filter(object_type=model_label, action=action).latest("created_at")
    assert (event.actor_type, event.proposal) == ("ai", proposal)
    return event


def gym(user, **fields):
    values = {
        "label": "Gym membership",
        "merchant": "GoodLife Fitness",
        "amount": Decimal("45.00"),
        "frequency": "monthly",
        "start_date": date(2026, 1, 15),
        **fields,
    }
    return RecurringExpense.objects.create(user=user, **values)


def job(user, **fields):
    values = {
        "label": "Library job",
        "kind": "side",
        "amount": Decimal("600.00"),
        "basis": "net",
        "frequency": "monthly",
        "start_date": date(2026, 9, 4),
        **fields,
    }
    return IncomePeriod.objects.create(user=user, **values)


def goal(user, **fields):
    values = {
        "name": "Jordan's bike",
        "kind": FundKind.GOAL,
        "target_amount": Decimal("1200.00"),
        "start_date": date(2026, 10, 1),
        "target_date": date(2027, 9, 30),
        **fields,
    }
    return SinkingFund.objects.create(user=user, **values)


def account(user, **fields):
    return Account.objects.create(
        user=user, **{"name": "Jordan's chequing", "type": "chequing", **fields}
    )


def row(user, merchant="Corner store", amount="-12.50", **fields):
    return Transaction.objects.create(
        user=user,
        account=fields.pop("account", None) or account(user),
        date=fields.pop("day", date(2026, 10, 10)),
        amount=Decimal(amount),
        merchant_name=merchant,
        kind=fields.pop("kind", "income" if Decimal(amount) > 0 else "expense"),
        **fields,
    )


def dining(user):
    return Category.objects.get(user=user, name="Dining")


# --- The tools ---


def test_the_delete_tools_are_strict_and_in_their_toolsets():
    for name, group in (
        ("delete_item", "deletes"),
        ("delete_merchant_label", "transactions"),
        ("delete_room_or_tuition", "registered"),
    ):
        kind = proposals.KINDS[name]
        assert kind.verb == "delete" and toolsets.of(name) == group
        assert kind.tool()["parameters"]["additionalProperties"] is False
        assert "only a proposal" in kind.description
    validate(proposals.KINDS["delete_item"].tool()["parameters"], {"ref": "exp-abcdefgh"})


@pytest.mark.parametrize(
    "question",
    [
        "Delete the gym membership",
        "Remove my bike goal",
        "Get rid of the dining budget",
        "Please erase that coffee transaction",
    ],
)
def test_delete_words_pick_the_deletes_toolset_first(question):
    assert toolsets.from_words(question)[0] == "deletes"


def test_a_delete_question_gets_the_plan_items_not_the_plan_adds():
    found = toolsets.from_words("Delete the rent expense and get rid of my car goal")
    assert found == ["deletes", "plan_items", "goals"]


def test_budgets_have_refs_in_get_budgets(alice, bob):
    budget = Budget.objects.create(
        user=alice, category=dining(alice), amount=Decimal("300.00"), start_date=date(2026, 1, 1)
    )
    data = prompt_data.budgets(alice, Span.containing(Period.MONTHLY, TODAY))
    assert data["budgets"][0]["ref"] == refs.ref(budget)
    assert refs.ref(budget).startswith("bud-")
    assert refs.find(bob, "budget", refs.ref(budget)) is None


def test_the_plan_leaves_out_a_row_marked_removed(alice):
    expense = gym(alice)
    gone = RecurringExpense.objects.get(pk=expense.pk)
    gone.removed = True
    result = compare(alice, [gone], TODAY)
    assert result.average_change == Decimal("45.00")
    fund = goal(alice)
    fund.removed = True
    assert compare(alice, [fund], TODAY).average_change > 0


# --- delete_item ---


def test_deleting_an_expense_previews_what_stays_and_the_plan_change(alice):
    expense = gym(alice)
    for day in (date(2026, 8, 15), date(2026, 9, 15)):
        row(alice, "GoodLife Fitness", "-45.00", day=day)
    found = delete(alice, expense)
    assert found.summary == "Delete the recurring expense “Gym membership”"
    assert found.model_summary == f"Delete the recurring expense {refs.ref(expense)}"
    rows = dict(found.preview["rows"])
    assert rows["Each payment"] == "$45.00 monthly"
    assert rows["Past payments"] == "2 transactions (they stay)"
    assert rows["Projected savings a month"] == "+$45.00 on average"
    assert rows["Projected savings over 12 months"] == "+$540.00"
    proposal = propose(alice, "delete_item", {"ref": refs.ref(expense)})
    assert proposal.verb == "delete" and proposal.is_delete
    proposals.confirm(alice, proposal)
    assert not RecurringExpense.objects.filter(pk=expense.pk).exists()
    assert Transaction.objects.filter(user=alice).count() == 2
    audited("planning.recurringexpense", proposal)
    proposal.refresh_from_db()
    assert proposal.applied == [
        {"type": "planning.recurringexpense", "id": str(expense.pk), "action": "delete"}
    ]


def test_deleting_income_lowers_projected_savings(alice):
    income = job(alice)
    found = delete(alice, income)
    assert found.summary == "Delete income “Library job”"
    rows = dict(found.preview["rows"])
    assert rows["Projected savings a month"] == "-$600.00 on average"
    proposals.confirm(alice, propose(alice, "delete_item", {"ref": refs.ref(income)}))
    assert not IncomePeriod.objects.filter(user=alice).exists()


def test_deleting_a_budget_takes_its_rollover_history(alice):
    budget = Budget.objects.create(
        user=alice, category=dining(alice), amount=Decimal("300.00"), start_date=date(2026, 1, 1)
    )
    RolloverEntry.objects.create(
        user=alice,
        budget=budget,
        run_start=date(2026, 9, 1),
        period="monthly",
        period_start=date(2026, 9, 1),
        period_end=date(2026, 9, 30),
        mode="carry_forward",
        budgeted=Decimal("300.00"),
        spent=Decimal("250.00"),
    )
    found = delete(alice, budget)
    assert found.summary == "Delete the Dining budget ($300.00 monthly)"
    rows = dict(found.preview["rows"])
    assert rows["Rollover history"] == "1 settled period (deleted with it)"
    assert rows["Projected savings a month"] == "+$300.00 on average"
    proposal = propose(alice, "delete_item", {"ref": refs.ref(budget)})
    proposals.confirm(alice, proposal)
    assert not Budget.objects.filter(user=alice).exists()
    assert not RolloverEntry.objects.filter(user=alice).exists()
    audited("budgets.budget", proposal)


def test_deleting_a_goal_takes_its_adjustments_and_never_names_it_to_the_model(alice):
    fund = goal(alice)
    FundAdjustment.objects.create(
        user=alice, fund=fund, amount=Decimal("100.00"), date=date(2026, 10, 5)
    )
    found = delete(alice, fund)
    assert found.summary == "Delete the goal “Jordan's bike”"
    assert "Jordan" not in json.dumps(found.tool_result())
    rows = dict(found.preview["rows"])
    assert rows["Saved so far"] == "$100.00"
    assert rows["Added or taken out"] == "1 entry (deleted with it)"
    assert "Projected savings a month" in rows
    proposal = propose(alice, "delete_item", {"ref": refs.ref(fund)})
    proposals.confirm(alice, proposal)
    assert not SinkingFund.objects.filter(user=alice).exists()
    assert not FundAdjustment.objects.filter(user=alice).exists()
    audited("budgets.fundadjustment", proposal)
    audited("budgets.sinkingfund", proposal)


def test_deleting_a_sinking_fund_keeps_its_linked_account(alice):
    linked = account(alice, type="savings")
    fund = goal(alice, kind=FundKind.FUND, name="Car insurance", account=linked)
    found = delete(alice, fund)
    assert found.summary == "Delete the sinking fund “Car insurance”"
    assert dict(found.preview["rows"])["Linked account"] == "Stays as it is"
    proposals.confirm(alice, propose(alice, "delete_item", {"ref": refs.ref(fund)}))
    assert Account.objects.filter(pk=linked.pk).exists()


def test_deleting_a_term_unlinks_its_items(alice):
    term = Term.objects.create(
        user=alice,
        kind="coop",
        name="Winter co-op",
        start_date=date(2027, 1, 4),
        end_date=date(2027, 4, 30),
    )
    income = job(alice, term=term)
    found = delete(alice, term)
    rows = dict(found.preview["rows"])
    assert rows["Linked income and expenses"] == "1 (they stay in the plan, unlinked)"
    assert "Projected savings a month" not in rows
    proposals.confirm(alice, propose(alice, "delete_item", {"ref": refs.ref(term)}))
    income.refresh_from_db()
    assert income.term is None


def test_deleting_a_manual_transaction_unlinks_its_transfer(alice):
    out = row(alice, "Transfer to savings", "-200.00")
    back = row(alice, "Transfer from chequing", "200.00", account=account(alice, type="savings"))
    Transaction.objects.filter(pk=out.pk).update(transfer_pair=back)
    Transaction.objects.filter(pk=back.pk).update(transfer_pair=out)
    found = delete(alice, out)
    assert found.summary == "Delete the transaction “Transfer to savings -$200.00 on Oct 10, 2026”"
    assert dict(found.preview["rows"])["Amount"] == "-$200.00 CAD"
    assert any("other half stays" in note for note in found.preview["notes"])
    proposal = propose(alice, "delete_item", {"ref": refs.ref(out)})
    proposals.confirm(alice, proposal)
    back.refresh_from_db()
    assert back.transfer_pair_id is None
    assert not Transaction.objects.filter(pk=out.pk).exists()


@pytest.mark.parametrize(
    "make, message",
    [
        (lambda user: account(user), "only archived \\(end_account\\)"),
        (lambda user: dining(user), "only archived \\(end_category\\)"),
        (lambda user: row(user, source="import"), "added by hand"),
        (lambda user: goal(user, archived=True), "There's no goal with that ref"),
    ],
)
def test_delete_item_refuses_what_it_cant_delete(alice, make, message):
    obj = make(alice)
    if isinstance(obj, SinkingFund):
        value = refs._row_ref("goal", alice.pk, obj.pk)
    else:
        value = refs.ref(obj)
    with pytest.raises(proposals.ProposalError, match=message):
        proposals.draft(alice, "delete_item", {"ref": value})


def test_delete_item_refuses_bad_and_other_users_refs(alice, bob):
    with pytest.raises(proposals.ProposalError, match="isn't a ref delete_item takes"):
        proposals.draft(alice, "delete_item", {"ref": "det-abcdefgh"})
    theirs = gym(bob)
    with pytest.raises(proposals.ProposalError, match="Call get_plan_items"):
        proposals.draft(alice, "delete_item", {"ref": refs.ref(theirs)})
    with pytest.raises(proposals.ProposalError, match="There's no budget"):
        proposals.draft(alice, "delete_item", {"ref": "bud-abcdefgh"})


def test_one_change_per_row_in_an_answer(alice):
    expense = gym(alice)
    first = delete(alice, expense)
    with pytest.raises(proposals.ProposalError, match="already proposed"):
        proposals.draft(alice, "delete_item", {"ref": refs.ref(expense)}, earlier=[first])
    ended = proposals.draft(
        alice, "end_plan_item", {"ref": refs.ref(expense), "end_date": "2026-12-31"}
    )
    with pytest.raises(proposals.ProposalError, match="already proposed"):
        proposals.draft(alice, "delete_item", {"ref": refs.ref(expense)}, earlier=[ended])


def test_a_row_deleted_since_stops_the_proposal(alice):
    expense = gym(alice)
    proposal = propose(alice, "delete_item", {"ref": refs.ref(expense)})
    expense.delete()
    assert proposals.present(proposal).problem.startswith("It no longer exists")
    with pytest.raises(ValidationError, match="no longer exists"):
        proposals.confirm(alice, proposal)


def test_a_delete_has_nothing_to_tweak(client, alice):
    proposal = propose(alice, "delete_item", {"ref": refs.ref(gym(alice))})
    with pytest.raises(proposals.ProposalError, match="nothing to tweak"):
        proposals.tweak_form(proposal)
    client.force_login(alice)
    response = client.get(reverse("ai_proposal_tweak", args=[proposal.pk]), follow=True)
    assert "nothing to tweak" in response.content.decode()


# --- Bundles: deletes are confirmed one by one ---


def bundle_of(user, *calls):
    drafts = []
    for name, arguments in calls:
        drafts.append(proposals.draft(user, name, arguments, earlier=drafts, today=TODAY))
    return drafts, proposals.save(user, None, None, drafts, TODAY)


def test_confirm_all_leaves_the_deletes_out(alice):
    expense = gym(alice)
    drafts, saved = bundle_of(
        alice,
        ("delete_item", {"ref": refs.ref(expense)}),
        ("set_category_budget", {"category": "Dining", "amount": "300", "period": "monthly"}),
    )
    bundle = saved[0].bundle
    result = proposals.bundle_result(alice, drafts, TODAY)
    assert "Deletes aren't in the effect" in result["note"]
    assert json.loads(bundle.effect) == proposals.effect(alice, [drafts[1].obj], TODAY)
    shown = proposals.present_bundle(bundle, TODAY)
    assert (shown.waiting, shown.pending) == (2, 1)
    done = proposals.confirm_bundle(alice, bundle)
    assert [p.tool for p in done] == ["set_category_budget"]
    assert RecurringExpense.objects.filter(pk=expense.pk).exists()
    delete_proposal = AIProposal.objects.get(tool="delete_item")
    assert delete_proposal.status == ProposalStatus.PENDING
    proposals.confirm(alice, delete_proposal)
    assert not RecurringExpense.objects.filter(pk=expense.pk).exists()


def test_a_bundle_of_only_deletes_has_no_confirm_all(alice):
    _, saved = bundle_of(
        alice,
        ("delete_item", {"ref": refs.ref(gym(alice))}),
        ("delete_item", {"ref": refs.ref(job(alice))}),
    )
    bundle = saved[0].bundle
    assert bundle.effect == ""
    with pytest.raises(ValidationError, match="Confirm each delete on its own"):
        proposals.confirm_bundle(alice, bundle)
    proposals.reject_bundle(alice, bundle)
    assert set(AIProposal.objects.values_list("status", flat=True)) == {ProposalStatus.REJECTED}


def test_the_pages_show_a_delete_in_red_with_its_own_confirm(client, alice):
    expense = gym(alice)
    _, saved = bundle_of(
        alice,
        ("delete_item", {"ref": refs.ref(expense)}),
        ("set_category_budget", {"category": "Dining", "amount": "300", "period": "monthly"}),
    )
    removing = next(p for p in saved if p.is_delete)
    client.force_login(alice)
    page = client.get(saved[0].bundle.get_absolute_url()).content.decode()
    assert 'class="proposal delete"' in page and '<span class="badge danger">Delete</span>' in page
    assert ">Confirm delete</button>" in page and ">Don't delete</button>" in page
    assert ">Confirm</button>" in page and ">Confirm all 2<" not in page
    assert "Confirm all leaves out the deletes" in page
    assert reverse("ai_proposal_tweak", args=[removing.pk]) not in page
    single = client.get(removing.get_absolute_url()).content.decode()
    assert ">Confirm delete</button>" in single and "Tweak" not in single
    response = client.post(removing.get_absolute_url(), {"decision": "confirm"}, follow=True)
    assert "Done: Delete the recurring expense" in response.content.decode()
    assert not RecurringExpense.objects.filter(pk=expense.pk).exists()


# --- delete_merchant_label ---


def test_delete_merchant_label_renames_the_rows_back(alice):
    sent = row(alice, "E-transfer (sent)", "-1500.00", raw_description=JANE_SENT)
    sent = Transaction.objects.get(pk=sent.pk)
    transaction_services.set_label(Actor.for_user(alice), sent, "Rent")
    sent.refresh_from_db()
    assert sent.merchant_name == "Rent"
    found = proposals.draft(alice, "delete_merchant_label", {"ref": refs.ref(sent)})
    assert found.summary == "Delete the e-transfer label “Rent”"
    assert dict(found.preview["rows"])["Transactions it renames back"] == "1"
    assert "jane" not in json.dumps(found.tool_result()).lower()
    proposal = propose(alice, "delete_merchant_label", {"ref": refs.ref(sent)})
    proposals.confirm(alice, proposal)
    assert not MerchantLabel.objects.filter(user=alice).exists()
    sent.refresh_from_db()
    assert sent.merchant_name != "Rent" and sent.amount == Decimal("-1500.00")
    audited("transactions.merchantlabel", proposal)


def test_delete_merchant_label_needs_a_label(alice):
    sent = row(alice, "E-transfer (sent)", "-1500.00", raw_description=JANE_SENT)
    with pytest.raises(proposals.ProposalError, match="no label to delete"):
        proposals.draft(alice, "delete_merchant_label", {"ref": refs.ref(sent)})
    with pytest.raises(proposals.ProposalError, match="Call find_transactions"):
        proposals.draft(alice, "delete_merchant_label", {"ref": "txn-abcdefgh"})


# --- delete_room_or_tuition ---


def test_delete_room_or_tuition(alice, bob):
    ContributionRoom.objects.create(user=alice, kind="tfsa", year=2026, room=Decimal("7000.00"))
    TuitionYear.objects.create(user=alice, year=2026, tuition=Decimal("6800.00"))
    room = proposals.draft(alice, "delete_room_or_tuition", {"entry": "tfsa", "year": 2026})
    assert room.summary == "Delete the TFSA room entered for 2026 ($7,000.00)"
    assert "own estimate" in room.preview["notes"][0]
    tuition = proposals.draft(alice, "delete_room_or_tuition", {"entry": "tuition", "year": 2026})
    assert tuition.summary == "Delete the tuition entered for 2026 ($6,800.00)"
    for arguments in ({"entry": "tfsa", "year": 2026}, {"entry": "tuition", "year": 2026}):
        proposal = propose(alice, "delete_room_or_tuition", arguments)
        proposals.confirm(alice, proposal)
    assert not ContributionRoom.objects.filter(user=alice).exists()
    assert not TuitionYear.objects.filter(user=alice).exists()
    with pytest.raises(proposals.ProposalError, match="no FHSA room entered for 2026"):
        proposals.draft(alice, "delete_room_or_tuition", {"entry": "fhsa", "year": 2026})
    TuitionYear.objects.create(user=bob, year=2025, tuition=Decimal("1.00"))
    with pytest.raises(proposals.ProposalError, match="no tuition entered for 2025"):
        proposals.draft(alice, "delete_room_or_tuition", {"entry": "tuition", "year": 2025})


# --- In a chat turn ---


def test_a_chat_turn_reads_plan_items_then_proposes_a_delete(alice, fake_llm):
    make_key(alice)
    make_settings(alice, enabled=True)
    expense = gym(alice)
    ref = refs.ref(expense)
    fake_llm.replies = [
        reply(tool_calls=[RawToolCall("c1", "get_plan_items", "{}")]),
        reply(tool_calls=[RawToolCall("c2", "delete_item", json.dumps({"ref": ref}))]),
        reply("Proposed. Confirm the delete on its card."),
    ]
    turn = chat.ask(alice, None, "Delete the gym membership", TimeBudget(200), today=TODAY)
    offered = [t["name"] for t in fake_llm.calls[0][3].tools]
    assert "delete_item" in offered and "get_plan_items" in offered
    assert [p.tool for p in turn.proposals] == ["delete_item"]
    assert turn.proposals[0].verb == "delete"
    assert RecurringExpense.objects.filter(pk=expense.pk).exists()
