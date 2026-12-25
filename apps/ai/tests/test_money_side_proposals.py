"""The money-side propose tools: manual accounts (add_account, update_account, end_account,
set_account_balance), categories (add_category, update_category, end_category), recategorizing
rows found by find_transactions (set_transaction_category), e-transfer labels
(set_merchant_label) and sinking funds (add_fund; update_goal changes a fund too). Rows are
named by refs only; account, fund and person names never reach the model; Plaid accounts have
no ref; synced rows' amounts and dates never change."""

import itertools
import json
from datetime import date
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse

from apps.ai import chat, prompt_data, proposals, refs, toolsets
from apps.ai.providers import RawToolCall
from apps.ai.schema import validate
from apps.banking import services as banking_services
from apps.banking.models import Account, BalanceSnapshot
from apps.budgets.models import FundKind, SinkingFund
from apps.core.audit import Actor
from apps.core.models import AuditEvent
from apps.core.timebudget import TimeBudget
from apps.transactions import services as transaction_services
from apps.transactions.models import Category, MerchantLabel, MerchantRule, Transaction

from .conftest import make_key, make_settings, reply

pytestmark = pytest.mark.django_db

TODAY = date(2026, 10, 24)
JANE_SENT = "[CW] INTERAC E-TRANSFER SENT JANE EXAMPLE"
JANE_RECEIVED = "[DS]INTERAC ETRNSFR RECEIVED JANE EXAMPLE"
PLAID_IDS = itertools.count(1)


@pytest.fixture(autouse=True)
def today(monkeypatch):
    monkeypatch.setattr("django.utils.timezone.localdate", lambda *args: TODAY)
    return TODAY


def propose(user, name, arguments):
    [saved] = proposals.save(user, None, None, [proposals.draft(user, name, arguments)])
    return saved


def make_account(user, **fields):
    values = {"name": "Jordan's Tangerine chequing", "type": "chequing", **fields}
    return Account.objects.create(user=user, **values)


def plaid_account(user):
    return make_account(user, name="Jordan's RBC chequing", source="plaid")


def add_row(user, account, merchant, amount, day=date(2026, 10, 10), **fields):
    return Transaction.objects.create(
        user=user,
        account=account,
        date=day,
        amount=Decimal(amount),
        merchant_name=merchant,
        **fields,
    )


def synced(user, account, raw, amount, merchant="E-transfer (sent)"):
    return transaction_services.create_synced_transaction(
        Actor.system(),
        account=account,
        plaid_transaction_id=f"p-{next(PLAID_IDS)}",
        date=date(2026, 10, 1),
        amount=Decimal(amount),
        pending=False,
        merchant_name=merchant,
        raw_description=raw,
        category=None,
        category_source="",
    )


def category(user, name):
    return Category.objects.get(user=user, name=name)


def audited(model_label, proposal, action):
    event = AuditEvent.objects.filter(object_type=model_label, action=action).latest("created_at")
    assert (event.actor_type, event.proposal) == ("ai", proposal)
    return event


# --- Refs and the read tools that hand them out ---


def test_manual_accounts_have_refs_and_plaid_ones_none(alice, bob):
    manual = make_account(alice)
    banking_services.record_balance(Actor.for_user(alice), manual, TODAY, Decimal("1200.00"))
    plaid = plaid_account(alice)
    hidden = make_account(alice, name="Jordan's old card", type="credit_card")
    hidden.include_in_net_worth = False
    hidden.save()
    data = prompt_data.accounts_overview(alice, TODAY)
    rows = {a.get("ref"): a for a in data["accounts"]}
    assert set(rows) == {refs.ref(manual), None}
    assert rows[refs.ref(manual)]["balance"] == "1200.00"
    assert data["not_in_net_worth"] == [
        {
            "line": f"{refs.stand_in(hidden)}: Credit card, no balance yet",
            "ref": refs.ref(hidden),
            "type": "Credit card",
            "currency": "CAD",
            "balance": None,
        }
    ]
    # A linked account has a stand-in for its name, and still no ref for the tools.
    linked = next(a for a in data["accounts"] if "ref" not in a)
    assert linked["line"].startswith(refs.stand_in(plaid))
    assert refs.find(alice, "account", refs.stand_in(plaid)) is None
    assert refs.find(alice, "account", refs.stand_in(manual)) == manual
    assert "Jordan" not in json.dumps(data)
    with pytest.raises(ValueError):
        refs.ref(plaid)
    assert refs.ref(manual).startswith("acct-")
    assert refs.find(bob, "account", refs.ref(manual)) is None
    manual.archived = True
    manual.save()
    assert refs.find(alice, "account", refs.ref(manual)) is None


def test_found_transactions_carry_refs_and_person_transfers(alice):
    account = make_account(alice)
    coffee = add_row(alice, account, "Tim Hortons", "-4.50")
    jane = synced(alice, account, JANE_SENT, "-1500")
    data = prompt_data.transaction_search(alice, date(2026, 9, 1), TODAY)
    by_ref = {row["ref"]: row for row in data["transactions"]}
    assert set(by_ref) == {refs.ref(coffee), refs.ref(jane)}
    assert "person_transfer" not in by_ref[refs.ref(coffee)]
    assert by_ref[refs.ref(jane)]["person_transfer"] is True
    assert "jane" not in json.dumps(data).lower()


def test_find_many_resolves_only_my_own_rows(alice, bob):
    mine = [add_row(alice, make_account(alice), "Uber Eats", "-20") for _ in range(3)]
    theirs = add_row(bob, make_account(bob), "Uber Eats", "-20")
    wanted = [refs.ref(row) for row in mine] + [refs.ref(theirs), "txn-nope", "cat-abcdefgh"]
    found = refs.find_many(alice, "transaction", [w.upper() for w in wanted])
    assert {row.pk for row in found.values()} == {row.pk for row in mine}


def test_funds_have_refs_in_get_goals_and_funds(alice):
    fund = SinkingFund.objects.create(
        user=alice, name="Gifts", target_amount="500", target_date=date(2026, 12, 15)
    )
    [item] = prompt_data.goals_and_funds(alice, TODAY)["items"]
    assert item["kind"] == "sinking fund" and item["ref"] == refs.ref(fund)


# --- Toolsets ---


def test_the_new_tools_sit_in_their_toolsets():
    assert toolsets.of("add_account") == toolsets.of("set_account_balance") == "manual_accounts"
    assert toolsets.of("add_category") == toolsets.of("end_category") == "categories"
    assert toolsets.of("set_transaction_category") == "transactions"
    assert toolsets.of("set_merchant_label") == "transactions"
    assert toolsets.of("add_fund") == "goals"
    assert toolsets.PAGES["accounts"] == "manual_accounts"
    assert toolsets.PAGES["categories"] == "categories"


@pytest.mark.parametrize(
    "question, wanted",
    [
        ("I opened a new savings account with $2,000 in it", "manual_accounts"),
        ("My Visa balance is $640 today", "manual_accounts"),
        ("I closed my old chequing account", "manual_accounts"),
        ("Add a category called Coffee", "categories"),
        ("Rename Dining to Eating out", "categories"),
        ("Put all my Uber Eats in Dining", "transactions"),
        ("Label the e-transfer I sent on the 1st as Rent", "transactions"),
        ("Set aside $500 for gifts by December 15", "goals"),
        ("Start a sinking fund for car insurance", "goals"),
    ],
)
def test_question_words_pick_the_new_toolsets(question, wanted):
    assert wanted in toolsets.from_words(question)


# --- add_account ---


def test_add_account_proposes_a_manual_account_with_a_balance(alice):
    tool = proposals.KINDS["add_account"].tool()["parameters"]
    arguments = {
        "name": "Tangerine savings",
        "type": "savings",
        "opening_balance": "2,000",
        "balance_date": "2026-10-20",
    }
    validate(tool, arguments)
    assert "last4" not in tool["properties"] and "institution_name" not in tool["properties"]
    found = proposals.draft(alice, "add_account", arguments)
    assert found.summary == "Add the savings account “Tangerine savings” (CAD)"
    assert found.model_summary == "Add a savings account (CAD)"
    assert dict(found.preview["rows"])["Balance"] == "$2,000.00 on Oct 20, 2026"
    assert found.tool_result()["summary"] == "Add a savings account (CAD)"
    proposal = propose(alice, "add_account", arguments)
    proposals.confirm(alice, proposal)
    account = Account.objects.get(user=alice)
    assert (account.name, account.type, account.source, account.currency) == (
        "Tangerine savings",
        "savings",
        "manual",
        "CAD",
    )
    snapshot = account.balances.get()
    assert (snapshot.balance, snapshot.date) == (Decimal("2000.00"), date(2026, 10, 20))
    audited("banking.account", proposal, "create")
    audited("banking.balancesnapshot", proposal, "create")


@pytest.mark.parametrize(
    "arguments, message",
    [
        ({"name": "Card 4520 1234 5678 9012", "type": "credit_card"}, "looks like it holds"),
        ({"name": "Visa", "type": "credit_card", "opening_balance": "lots"}, "Amounts are CAD"),
    ],
)
def test_add_account_refuses_numbers_and_bad_amounts(alice, arguments, message):
    with pytest.raises(proposals.ProposalError, match=message):
        proposals.draft(alice, "add_account", arguments)


def test_a_chat_balance_in_the_future_is_refused(alice):
    arguments = {
        "name": "Visa",
        "type": "credit_card",
        "opening_balance": "50",
        "balance_date": "2026-11-30",
    }
    with pytest.raises(proposals.ProposalError, match="today or a day already past"):
        proposals.draft(alice, "add_account", arguments, today=TODAY)


def test_tweaking_a_new_account_keeps_its_opening_balance(alice):
    proposal = propose(alice, "add_account", {"name": "Visa", "type": "credit_card"})
    data = {
        "name": "Visa",
        "type": "credit_card",
        "currency": "CAD",
        "opening_balance": "640.00",
        "balance_date": "2026-10-24",
    }
    form = proposals.tweak_form(proposal, data)
    assert set(form.fields) == {"name", "type", "currency", "opening_balance", "balance_date"}
    assert form.is_valid(), form.errors
    proposals.tweak(alice, proposal, form)
    proposal.refresh_from_db()
    assert proposal.status == "pending" and proposal.tweaked
    proposals.confirm(alice, proposal)
    assert BalanceSnapshot.objects.get(user=alice).balance == Decimal("640.00")


# --- update_account, end_account, set_account_balance ---


def test_update_account_by_ref_never_tells_the_model_the_name(alice):
    account = make_account(alice)
    ref = refs.ref(account)
    found = proposals.draft(
        alice, "update_account", {"account": ref, "name": "Everyday", "include_in_net_worth": False}
    )
    assert found.summary == (
        "Change the account “Jordan's Tangerine chequing”: rename it “Everyday” and left out "
        "of net worth"
    )
    assert found.model_summary == f"Change account {ref}: a new name and left out of net worth"
    assert "Jordan" not in json.dumps(found.tool_result())
    proposal = propose(alice, "update_account", {"account": ref, "type": "savings"})
    proposals.confirm(alice, proposal)
    account.refresh_from_db()
    assert (account.name, account.type) == ("Jordan's Tangerine chequing", "savings")
    audited("banking.account", proposal, "update")


def test_account_tools_refuse_plaid_archived_and_other_users_accounts(alice, bob):
    archived = make_account(alice, archived=True)
    others = make_account(bob)
    plaid = plaid_account(alice)
    plaid_ref = refs._row_ref("acct", alice.pk, plaid.pk)
    for ref in (
        "acct-nope",
        refs.ref(others),
        plaid_ref,
        refs._row_ref("acct", alice.pk, archived.pk),
    ):
        for name, extra in (
            ("update_account", {"type": "savings"}),
            ("end_account", {}),
            ("set_account_balance", {"balance": "5"}),
        ):
            with pytest.raises(proposals.ProposalError, match="no manual account with that ref"):
                proposals.draft(alice, name, {"account": ref, **extra})
    with pytest.raises(proposals.ProposalError, match="Give a new name"):
        proposals.draft(alice, "update_account", {"account": refs.ref(make_account(alice))})


def test_end_account_archives_it_and_keeps_its_history(alice):
    account = make_account(alice)
    add_row(alice, account, "Tim Hortons", "-4.50")
    proposal = propose(alice, "end_account", {"account": refs.ref(account)})
    assert proposal.summary == "Archive the account “Jordan's Tangerine chequing”"
    assert proposal.verb == "end"
    assert dict(proposal.preview_data["rows"])["Transactions"] == "1 (they stay)"
    proposals.confirm(alice, proposal)
    account.refresh_from_db()
    assert account.archived and account.transactions.count() == 1
    audited("banking.account", proposal, "update")


def test_end_account_can_be_tweaked_to_another_account(alice):
    first, second = make_account(alice), make_account(alice, name="Second")
    proposal = propose(alice, "end_account", {"account": refs.ref(first)})
    form = proposals.tweak_form(proposal, {"account": str(second.pk)})
    assert form.is_valid(), form.errors
    proposals.tweak(alice, proposal, form)
    proposals.confirm(alice, proposal)
    first.refresh_from_db()
    second.refresh_from_db()
    assert (first.archived, second.archived) == (False, True)


def test_set_account_balance_records_or_replaces_the_days_balance(alice):
    account = make_account(alice, type="credit_card")
    actor = Actor.for_user(alice)
    banking_services.record_balance(actor, account, date(2026, 10, 1), Decimal("300.00"))
    banking_services.record_balance(actor, account, TODAY, Decimal("500.00"))
    ref = refs.ref(account)
    found = proposals.draft(alice, "set_account_balance", {"account": ref, "balance": "640"})
    rows = dict(found.preview["rows"])
    assert rows["Balance"] == "$640.00" and rows["Replaces"] == "$500.00"
    assert rows["Before that"] == "$300.00 on Oct 1, 2026"
    assert found.model_summary == f"Record $640.00 on Oct 24, 2026 as account {ref}'s balance"
    assert "amount owed" in found.preview["notes"][0]
    proposal = propose(alice, "set_account_balance", {"account": ref, "balance": "640"})
    proposals.confirm(alice, proposal)
    assert account.balances.get(date=TODAY).balance == Decimal("640.00")
    assert account.balances.count() == 2
    audited("banking.balancesnapshot", proposal, "update")
    first = proposals.draft(alice, "set_account_balance", {"account": ref, "balance": "1"})
    with pytest.raises(proposals.ProposalError, match="already proposed this account's balance"):
        proposals.draft(alice, "set_account_balance", {"account": ref, "balance": "2"}, [first])


def test_a_new_balance_and_an_overdraft(alice):
    account = make_account(alice)
    ref = refs.ref(account)
    proposal = propose(
        alice, "set_account_balance", {"account": ref, "balance": "-50.00", "date": "2026-10-20"}
    )
    proposals.confirm(alice, proposal)
    snapshot = account.balances.get()
    assert (snapshot.balance, snapshot.date) == (Decimal("-50.00"), date(2026, 10, 20))
    audited("banking.balancesnapshot", proposal, "create")


# --- Categories ---


def test_add_category_with_a_parent_by_ref(alice):
    dining = category(alice, "Dining")
    tool = proposals.KINDS["add_category"].tool()["parameters"]
    arguments = {"name": "Coffee", "parent_ref": refs.ref(dining)}
    validate(tool, arguments)
    found = proposals.draft(alice, "add_category", arguments)
    assert found.summary == "Add the expense category “Coffee” under Dining"
    proposal = propose(alice, "add_category", arguments)
    proposals.confirm(alice, proposal)
    coffee = category(alice, "Coffee")
    assert (coffee.parent, coffee.kind) == (dining, "expense")
    audited("transactions.category", proposal, "create")


def test_add_category_refuses_a_taken_name_and_a_bad_parent(alice, bob):
    with pytest.raises(proposals.ProposalError, match="already have a category with this name"):
        proposals.draft(alice, "add_category", {"name": "dining"})
    with pytest.raises(proposals.ProposalError, match="no active parent category"):
        proposals.draft(
            alice, "add_category", {"name": "X", "parent_ref": refs.ref(category(bob, "Dining"))}
        )
    with pytest.raises(proposals.ProposalError, match="same kind as its parent"):
        proposals.draft(
            alice,
            "add_category",
            {"name": "X", "kind": "income", "parent_ref": refs.ref(category(alice, "Dining"))},
        )
    first = proposals.draft(alice, "add_category", {"name": "Coffee"})
    with pytest.raises(proposals.ProposalError, match="already proposed a category"):
        proposals.draft(alice, "add_category", {"name": "coffee"}, [first])


def test_update_category_renames_it(alice):
    dining = category(alice, "Dining")
    ref = refs.ref(dining)
    found = proposals.draft(alice, "update_category", {"ref": ref, "name": "Eating out"})
    assert found.summary == "Rename the category “Dining” to “Eating out”"
    with pytest.raises(proposals.ProposalError, match="already called Dining"):
        proposals.draft(alice, "update_category", {"ref": ref, "name": "Dining"})
    with pytest.raises(proposals.ProposalError, match="already have a category"):
        proposals.draft(alice, "update_category", {"ref": ref, "name": "groceries"})
    proposal = propose(alice, "update_category", {"ref": ref, "name": "Eating"})
    form = proposals.tweak_form(proposal)  # Adjust was a server error
    assert list(form.fields) == ["name"]
    form = proposals.tweak_form(proposal, {"name": "Eating out"})
    assert form.is_valid(), form.errors
    proposal = proposals.tweak(alice, proposal, form)
    proposals.confirm(alice, proposal)
    dining.refresh_from_db()
    assert dining.name == "Eating out"
    audited("transactions.category", proposal, "update")


def test_end_category_archives_it_and_an_archived_one_has_no_ref(alice):
    dining = category(alice, "Dining")
    proposal = propose(alice, "end_category", {"ref": refs.ref(dining)})
    assert proposal.summary == "Archive the category “Dining”"
    proposals.confirm(alice, proposal)
    dining.refresh_from_db()
    assert dining.archived
    with pytest.raises(proposals.ProposalError, match="no active category with that ref"):
        proposals.draft(alice, "end_category", {"ref": refs.ref(dining)})


# --- set_transaction_category ---


def test_recategorize_found_rows_and_learn_the_merchant(alice):
    account = make_account(alice)
    groceries = category(alice, "Groceries")
    rows = [add_row(alice, account, "Uber Eats", "-23.40", category=groceries) for _ in range(2)]
    arguments = {"refs": [refs.ref(row) for row in rows], "category": "dining"}
    validate(proposals.KINDS["set_transaction_category"].tool()["parameters"], arguments)
    found = proposals.draft(alice, "set_transaction_category", arguments)
    assert found.summary == "Put 2 transactions in Dining"
    preview = dict(found.preview["rows"])
    assert preview["Oct 10, 2026 · Uber Eats · -$23.40"] == "now Groceries"
    proposal = propose(alice, "set_transaction_category", arguments)
    proposals.confirm(alice, proposal)
    for row in rows:
        row.refresh_from_db()
        assert (row.category.name, row.category_source) == ("Dining", "user")
    rule = MerchantRule.objects.get(user=alice, merchant_key="uber eats")
    assert rule.category.name == "Dining"
    audited("transactions.transaction", proposal, "update")


def test_include_similar_moves_the_merchants_other_rows_but_not_users_picks(alice):
    account = make_account(alice)
    named = add_row(alice, account, "Uber Eats", "-10")
    other = add_row(alice, account, "Uber Eats", "-12", day=date(2026, 6, 1))
    picked = add_row(
        alice,
        account,
        "Uber Eats",
        "-14",
        category=category(alice, "Groceries"),
        category_source="user",
    )
    elsewhere = add_row(alice, account, "Tim Hortons", "-4")
    arguments = {"refs": [refs.ref(named)], "category": "Dining", "include_similar": True}
    found = proposals.draft(alice, "set_transaction_category", arguments)
    assert found.summary == "Put 1 transaction and 1 more from the same merchants in Dining"
    proposals.confirm(alice, propose(alice, "set_transaction_category", arguments))
    names = {
        row.pk: (row.category.name if row.category_id else None)
        for row in Transaction.objects.filter(user=alice)
    }
    assert names == {
        named.pk: "Dining",
        other.pk: "Dining",
        picked.pk: "Groceries",
        elsewhere.pk: None,
    }
    assert Transaction.objects.get(pk=other.pk).category_source == "learned"


def test_recategorizing_a_synced_row_never_changes_its_amount_or_date(alice):
    account = plaid_account(alice)
    row = synced(alice, account, "UBER EATS TORONTO", "-23.40", merchant="Uber Eats")
    before = (row.amount, row.date, row.merchant_name, row.plaid_transaction_id)
    proposals.confirm(
        alice,
        propose(alice, "set_transaction_category", {"refs": [refs.ref(row)], "category": "Dining"}),
    )
    row.refresh_from_db()
    assert (row.amount, row.date, row.merchant_name, row.plaid_transaction_id) == before
    assert row.category.name == "Dining"
    assert set(proposals.KINDS["set_transaction_category"].fields) == {
        "transactions",
        "category",
        "include_similar",
    }


def test_recategorize_refuses_bad_refs_and_rows_already_in_it(alice, bob):
    account = make_account(alice)
    dining_row = add_row(alice, account, "Pizza", "-20", category=category(alice, "Dining"))
    theirs = add_row(bob, make_account(bob), "Pizza", "-20")
    for bad in (["txn-nope"], [refs.ref(theirs)], [refs.ref(dining_row), "txn-abcdefgh"]):
        with pytest.raises(proposals.ProposalError, match="no transaction with that ref"):
            proposals.draft(alice, "set_transaction_category", {"refs": bad, "category": "Dining"})
    ref = [refs.ref(dining_row)]
    with pytest.raises(proposals.ProposalError, match="already in Dining"):
        proposals.draft(alice, "set_transaction_category", {"refs": ref, "category": "Dining"})
    with pytest.raises(proposals.ProposalError, match="no category called"):
        proposals.draft(alice, "set_transaction_category", {"refs": ref, "category": "Yachts"})
    first = proposals.draft(alice, "set_transaction_category", {"refs": ref, "category": "Rent"})
    with pytest.raises(proposals.ProposalError, match="already proposed a category for some"):
        proposals.draft(
            alice, "set_transaction_category", {"refs": ref, "category": "Groceries"}, [first]
        )


def test_a_deleted_row_stops_the_proposal(alice):
    row = add_row(alice, make_account(alice), "Pizza", "-20")
    proposal = propose(
        alice, "set_transaction_category", {"refs": [refs.ref(row)], "category": "Dining"}
    )
    row.delete()
    assert proposals.present(proposal).problem == "One of its transactions no longer exists."


def test_tweaking_recategorize_changes_the_category(alice):
    row = add_row(alice, make_account(alice), "Pizza", "-20")
    proposal = propose(
        alice, "set_transaction_category", {"refs": [refs.ref(row)], "category": "Dining"}
    )
    groceries = category(alice, "Groceries")
    form = proposals.tweak_form(proposal, {"category": str(groceries.pk)})
    assert form.is_valid(), form.errors
    proposals.tweak(alice, proposal, form)
    proposals.confirm(alice, proposal)
    row.refresh_from_db()
    assert row.category == groceries


# --- set_merchant_label ---


def test_set_merchant_label_labels_the_person_by_a_row_ref(alice):
    account = plaid_account(alice)
    sent = synced(alice, account, JANE_SENT, "-1500")
    received = synced(alice, account, JANE_RECEIVED, "250", merchant="E-transfer (received)")
    ref = refs.ref(sent)
    found = proposals.draft(alice, "set_merchant_label", {"ref": ref, "label": "Rent"})
    assert found.summary == "Label this e-transfer person “Rent”"
    rows = dict(found.preview["rows"])
    assert rows["Now"] == "E-transfer (sent)" and rows["Transactions it renames"] == "2"
    assert "jane" not in json.dumps(found.tool_result()).lower()
    proposal = propose(alice, "set_merchant_label", {"ref": ref, "label": "Rent"})
    proposals.confirm(alice, proposal)
    label = MerchantLabel.objects.get(user=alice)
    assert label.label == "Rent" and label.counterparty_hash == sent.counterparty_hash
    for row in (sent, received):
        before = (row.amount, row.date)
        row.refresh_from_db()
        assert row.merchant_name == "Rent" and (row.amount, row.date) == before
    audited("transactions.merchantlabel", proposal, "create")
    renamed = proposals.draft(alice, "set_merchant_label", {"ref": ref, "label": "Roommate"})
    assert renamed.summary == "Rename the e-transfer label “Rent” to “Roommate”"


def test_set_merchant_label_refuses_rows_that_are_not_person_transfers(alice):
    row = add_row(alice, make_account(alice), "Pizza", "-20", raw_description="PIZZA NOVA")
    with pytest.raises(proposals.ProposalError, match="isn't a transfer to or from a person"):
        proposals.draft(alice, "set_merchant_label", {"ref": refs.ref(row), "label": "Rent"})
    sent = synced(alice, make_account(alice), JANE_SENT, "-1500")
    for label, message in (
        ("E-transfer (sent)", "Pick a label of your own"),
        ("Card 4520 1234 5678 9012", "account number|looks like it holds"),
    ):
        with pytest.raises(proposals.ProposalError, match=message):
            proposals.draft(alice, "set_merchant_label", {"ref": refs.ref(sent), "label": label})


# --- add_fund ---


def test_add_fund_proposes_a_repeating_sinking_fund(alice):
    arguments = {
        "name": "Jordan's gifts",
        "target_amount": "500",
        "target_date": "2026-12-15",
        "frequency": "yearly",
    }
    validate(proposals.KINDS["add_fund"].tool()["parameters"], arguments)
    found = proposals.draft(alice, "add_fund", arguments, today=TODAY)
    assert (
        found.summary
        == "Add the sinking fund “Jordan's gifts”: $500.00 by Dec 15, 2026, every year"
    )
    assert found.model_summary == "Add a sinking fund: $500.00 by Dec 15, 2026"
    rows = dict(found.preview["rows"])
    assert rows["Fund"] == "Jordan's gifts" and rows["Repeats"] == "Every year"
    bundle = proposals.bundle_result(alice, [found], TODAY)
    assert "effect_on_projected_monthly_savings" in bundle
    proposal = propose(alice, "add_fund", arguments)
    proposals.confirm(alice, proposal)
    fund = SinkingFund.objects.get(user=alice)
    assert (fund.kind, fund.frequency, fund.target_amount) == (
        FundKind.FUND,
        "yearly",
        Decimal("500.00"),
    )
    audited("budgets.sinkingfund", proposal, "create")


# --- In a chat turn ---


@pytest.fixture
def ready(alice):
    make_key(alice)
    make_settings(alice, enabled=True)
    return alice


def test_a_chat_turn_finds_rows_then_recategorizes_them(ready, fake_llm):
    account = make_account(ready)
    row = add_row(ready, account, "Uber Eats", "-23.40")
    ref = refs.ref(row)
    fake_llm.replies = [
        reply(
            tool_calls=[RawToolCall("c1", "find_transactions", json.dumps({"merchant": "uber"}))]
        ),
        reply(
            tool_calls=[
                RawToolCall(
                    "c2",
                    "set_transaction_category",
                    json.dumps({"refs": [ref], "category": "Dining", "include_similar": True}),
                )
            ]
        ),
        reply("Proposed. Confirm it below."),
    ]
    turn = chat.ask(ready, None, "Put all my Uber Eats in Dining", TimeBudget(200), today=TODAY)
    assert [p.tool for p in turn.proposals] == ["set_transaction_category"]
    assert "set_transaction_category" in [t["name"] for t in fake_llm.calls[0][3].tools]
    sent = json.dumps([m for call in fake_llm.calls for m in call[3].messages])
    assert ref in sent and "Jordan" not in sent and str(row.pk) not in sent


def test_a_chat_turn_reads_account_refs_then_records_a_balance(ready, fake_llm):
    account = make_account(ready, type="credit_card")
    ref = refs.ref(account)
    fake_llm.replies = [
        reply(tool_calls=[RawToolCall("c1", "get_accounts", "{}")]),
        reply(
            tool_calls=[
                RawToolCall(
                    "c2", "set_account_balance", json.dumps({"account": ref, "balance": "640"})
                )
            ]
        ),
        reply("Proposed."),
    ]
    turn = chat.ask(ready, None, "My Visa balance is $640 today", TimeBudget(200), today=TODAY)
    assert [p.tool for p in turn.proposals] == ["set_account_balance"]
    sent = json.dumps([m for call in fake_llm.calls for m in call[3].messages])
    assert ref in sent and "Jordan" not in sent and "Tangerine" not in sent


def test_a_chat_balance_without_a_date_is_on_the_turns_today(alice):
    ref = refs.ref(make_account(alice))
    turn_day = date(2026, 10, 20)
    first = proposals.draft(
        alice, "set_account_balance", {"account": ref, "balance": "5"}, today=turn_day
    )
    assert first.values["date"] == turn_day
    with pytest.raises(proposals.ProposalError, match="already proposed this account's balance"):
        proposals.draft(
            alice,
            "set_account_balance",
            {"account": ref, "balance": "6", "date": "2026-10-20"},
            [first],
            today=turn_day,
        )


# --- Adding a transaction ---

LUNCH = {
    "direction": "spent",
    "amount": "14.50",
    "merchant": "Pho Dau Bo",
    "category": "dining",
    "date": "2026-10-23",
}


def wallet(user, **fields):
    return make_account(user, **{"name": "Wallet", "type": "other", **fields})


def test_adds_a_cash_purchase_to_the_only_account_kept_by_hand(alice):
    account = wallet(alice)
    plaid_account(alice)
    make_account(alice, name="My TFSA", type="tfsa")  # no purchases in there
    validate(proposals.KINDS["add_transaction"].tool()["parameters"], LUNCH)
    saved = propose(alice, "add_transaction", LUNCH)
    assert saved.summary == "Add “Pho Dau Bo” to Wallet: $14.50 spent on Oct 23, 2026"
    assert saved.preview_data["rows"] == [
        ["Merchant", "Pho Dau Bo"],
        ["Spent", "$14.50"],
        ["Date", "Oct 23, 2026"],
        ["Category", "Dining"],
        ["Account type", "Other"],
    ]
    assert not Transaction.objects.exists()

    proposals.confirm(alice, saved)
    row = Transaction.objects.get()
    assert (row.account, row.amount, row.date) == (account, Decimal("-14.50"), date(2026, 10, 23))
    assert (row.category.name, row.kind, row.source) == ("Dining", "expense", "manual")
    event = AuditEvent.objects.get(object_id=str(row.pk), action="create")
    assert event.proposal_id == saved.pk
    # The category sticks for the merchant, as when it's picked on the page.
    assert MerchantRule.objects.get(user=alice).category.name == "Dining"


def test_a_transaction_defaults_to_today_and_the_merchants_usual_category(alice):
    wallet(alice)
    transaction_services.learn_rule(
        Actor.for_user(alice), alice, "Barber", Category.objects.get(user=alice, name="Shopping")
    )
    saved = propose(
        alice, "add_transaction", {"direction": "spent", "amount": "30", "merchant": "Barber"}
    )
    rows = dict(saved.preview_data["rows"])
    assert (rows["Date"], rows["Category"]) == ("Oct 24, 2026", "Shopping")


def test_money_received_is_saved_as_income(alice):
    wallet(alice)
    saved = propose(
        alice, "add_transaction", {"direction": "received", "amount": "$40", "merchant": "Tutoring"}
    )
    assert dict(saved.preview_data["rows"])["Received"] == "$40.00"
    proposals.confirm(alice, saved)
    row = Transaction.objects.get()
    assert (row.amount, row.kind) == (Decimal("40.00"), "income")


def test_the_account_is_the_one_last_used_by_hand_or_the_one_named(alice):
    first, second = wallet(alice), wallet(alice, name="Jar")
    with pytest.raises(proposals.ProposalError, match="no one obvious account"):
        propose(alice, "add_transaction", LUNCH)
    named = propose(alice, "add_transaction", {**LUNCH, "account": refs.ref(first)})
    assert "to Wallet" in named.summary
    transaction_services.create_transaction(
        Actor.for_user(alice), account=second, merchant_name="Tip", amount=Decimal("-2"), date=TODAY
    )
    assert "to Jar" in propose(alice, "add_transaction", LUNCH).summary


def test_cash_with_nowhere_to_go_brings_its_own_account(alice):
    """Paying cash took three messages and an empty account first (ISSUE-416)."""
    make_account(alice, name="Chequing"), make_account(alice, name="Savings", type="savings")
    with pytest.raises(proposals.ProposalError, match='call this again now with "cash"'):
        propose(alice, "add_transaction", LUNCH)
    paid_cash = {**LUNCH, "account": "cash"}
    first = propose(alice, "add_transaction", paid_cash)
    second = propose(alice, "add_transaction", {**paid_cash, "merchant": "Bao Corner"})
    assert first.summary == ("Add “Pho Dau Bo” to a new Cash account: $14.50 spent on Oct 23, 2026")
    assert ["New account", "Cash, kept by hand"] in first.preview_data["rows"]
    form = proposals.tweak_form(first)
    assert ("", "Cash (a new account)") in list(form.fields["account"].choices)
    assert Account.objects.count() == 2

    proposals.confirm(alice, first)
    account = Transaction.objects.get().account
    assert (account.name, account.type, account.currency) == ("Cash", "other", "CAD")
    assert (account.user, account.source) == (alice, "manual")
    # The one still waiting goes in the account the first one made.
    proposals.confirm(alice, second)
    assert Transaction.objects.filter(account=account).count() == 2
    assert Account.objects.count() == 3


@pytest.mark.parametrize("debt", ["credit_card", "line_of_credit", "loan"])
def test_cash_never_comes_out_of_a_card_or_a_loan(alice, debt):
    """The last purchase added by hand was on the card, so a cash lunch went there too."""
    make_account(alice, name="Chequing")
    card = make_account(alice, name="Visa", type=debt)
    transaction_services.create_transaction(
        Actor.for_user(alice), account=card, merchant_name="Tip", amount=Decimal(-2), date=TODAY
    )
    saved = propose(alice, "add_transaction", {**LUNCH, "account": "cash"})
    assert "to a new Cash account" in saved.summary
    assert "to Visa" in propose(alice, "add_transaction", LUNCH).summary  # it doesn't say cash
    cash = wallet(alice, name="Cash")
    again = propose(alice, "add_transaction", {**LUNCH, "account": "cash"})
    assert again.args_data["account"] == str(cash.pk)


def test_cash_in_a_chequing_account_says_why_and_tweak_adds_a_cash_account(alice):
    chequing = make_account(alice, name="Everyday")
    why = ["Paid in cash", "You have no Cash account; Tweak can add one"]
    assert why not in propose(alice, "add_transaction", LUNCH).preview_data["rows"]
    saved = propose(alice, "add_transaction", {**LUNCH, "account": "cash"})
    assert saved.args_data["account"] == str(chequing.pk)
    assert why in saved.preview_data["rows"]
    data = {
        "merchant": "Pho Dau Bo",
        "direction": "spent",
        "amount": "14.50",
        "date": "2026-10-23",
        "category": "",
        "account": "",
    }
    form = proposals.tweak_form(saved, data)
    assert ("", "Cash (a new account)") in list(form.fields["account"].choices)
    assert form.is_valid(), form.errors
    saved = proposals.tweak(alice, saved, form)
    assert "to a new Cash account" in saved.summary and why not in saved.preview_data["rows"]


def test_a_new_cash_account_can_be_changed_for_another_before_confirming(alice):
    savings = make_account(alice, name="Savings", type="savings")
    make_account(alice, name="Chequing")
    saved = propose(alice, "add_transaction", {**LUNCH, "account": "cash"})
    data = {
        "merchant": "Pho Tien",
        "direction": "spent",
        "amount": "16.00",
        "date": "2026-10-22",
        "category": "",
        "account": "",
    }
    for account, said in (("", "a new Cash account"), (str(savings.pk), "Savings")):
        form = proposals.tweak_form(saved, {**data, "account": account})
        assert form.is_valid(), form.errors
        saved = proposals.tweak(alice, saved, form)
        assert saved.summary == f"Add “Pho Tien” to {said}: $16.00 spent on Oct 22, 2026"


def test_the_account_is_found_by_the_users_own_words_and_never_guessed(alice, bob):
    """ "From Wealthsimple Cash" was proposed on the chequing account it was last used with."""
    chequing = make_account(alice, name="BMO Student Chequing")
    cash = make_account(alice, name="Wealthsimple Cash", type="savings")
    dollars = make_account(alice, name="BMO US Dollar", type="savings", currency="USD")
    make_account(alice, name="Wealthsimple TFSA", type="tfsa")
    make_account(alice, name="Old Tangerine", archived=True)
    make_account(bob, name="Zenith")
    transaction_services.create_transaction(
        Actor.for_user(alice), account=chequing, merchant_name="Tip", amount=Decimal(-2), date=TODAY
    )

    def paid(said):
        return proposals.draft(alice, "add_transaction", {**LUNCH, "account": said}, today=TODAY)

    for said, account in (
        ("Wealthsimple Cash", cash),
        ("my wealthsimple cash account", cash),
        ("Wealthsimple", cash),  # nothing is bought from a TFSA
        ("bmo chequing", chequing),
        ("BMO US dollar", dollars),
        ("cash", chequing),  # how it was paid, not an account: the usual one
        ("", chequing),
    ):
        assert paid(said).values["account"] == account, said
    for said, message in (
        ("Zenith", 'goes by "Zenith"'),
        ("Tangerine", 'goes by "Tangerine"'),
        ("BMO", '^2 of the user\'s accounts could be "BMO"'),
        ("savings", "^2 of the user's accounts"),
    ):
        with pytest.raises(proposals.ProposalError, match=message) as error:
            paid(said)
        assert "Student" not in str(error.value) and "Dollar" not in str(error.value)
    # An account called just that is the account.
    wallet(alice, name="Cash")
    assert paid("cash").values["account"].name == "Cash"
    balance = {"account": "bmo chequing", "balance": "5"}
    assert proposals.draft(alice, "set_account_balance", balance).values["account"] == chequing


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"amount": "0"}, "more than 0"),
        ({"amount": "about ten"}, "digits"),
        ({"date": "2026-10-25"}, "hasn't happened yet"),
        ({"category": "Fun"}, "no category called"),
        ({"merchant": "me@example.com"}, "looks like it holds"),
        ({"account": "acct-nope"}, "no manual account"),
    ],
)
def test_a_transaction_that_cant_be_added_says_why(alice, changes, message):
    wallet(alice)
    with pytest.raises(proposals.ProposalError, match=message):
        proposals.draft(alice, "add_transaction", {**LUNCH, **changes}, today=TODAY)


def test_never_a_linked_account_or_anothers(alice, bob):
    plaid_account(alice)
    with pytest.raises(proposals.ProposalError, match="no account kept by hand"):
        propose(alice, "add_transaction", LUNCH)
    for name, extra in (("add_transaction", LUNCH), ("set_account_balance", {"balance": "5"})):
        with pytest.raises(proposals.ProposalError, match="linked to its bank"):
            propose(alice, name, {**extra, "account": "my RBC account"})
    with pytest.raises(proposals.ProposalError, match="no manual account"):
        propose(alice, "add_transaction", {**LUNCH, "account": refs.ref(wallet(bob))})


def test_never_an_investment_account(alice):
    account = wallet(alice)
    tfsa = make_account(alice, name="My TFSA", type="tfsa")
    with pytest.raises(proposals.ProposalError, match="investment account"):
        propose(alice, "add_transaction", {**LUNCH, "account": refs.ref(tfsa)})
    saved = propose(alice, "add_transaction", LUNCH)
    assert set(proposals.tweak_form(saved).fields["account"].queryset) == {account}
    # Turned into one before it's confirmed.
    Account.objects.filter(pk=account.pk).update(type="tfsa")
    with pytest.raises(ValidationError, match="investment account"):
        proposals.confirm(alice, saved)
    assert not Transaction.objects.exists()


def test_a_transaction_is_proposed_once_an_answer(alice):
    wallet(alice)
    first = proposals.draft(alice, "add_transaction", LUNCH, today=TODAY)
    with pytest.raises(proposals.ProposalError, match="already proposed"):
        proposals.draft(alice, "add_transaction", LUNCH, earlier=[first], today=TODAY)
    other = {**LUNCH, "amount": "3.00"}
    proposals.draft(alice, "add_transaction", other, earlier=[first], today=TODAY)


def test_two_things_at_the_same_price_are_two_purchases(alice):
    """ "Tea 3 and bus 3" proposed only the tea: an unsaved row has no merchant_key yet
    (ISSUE-807)."""
    wallet(alice)
    tea, bus = ({**LUNCH, "amount": "3.00", "merchant": name} for name in ("Tea", "Bus"))
    first = proposals.draft(alice, "add_transaction", tea, today=TODAY)
    second = proposals.draft(alice, "add_transaction", bus, earlier=[first], today=TODAY)
    assert "“Bus”" in second.summary
    again = {**tea, "merchant": " tea "}  # case and spacing don't make it another place
    with pytest.raises(proposals.ProposalError, match="already proposed"):
        proposals.draft(alice, "add_transaction", again, earlier=[first, second], today=TODAY)


def test_a_transaction_you_already_have_is_pointed_out(alice):
    account = wallet(alice)
    add_row(alice, account, "Pho Dau Bo", "-14.50", date(2026, 10, 23))
    found = proposals.draft(alice, "add_transaction", LUNCH, today=TODAY)
    said = found.tool_result()["preview"]["notes"]
    assert "already has a transaction for this amount" in said[0]


def test_a_second_one_from_the_same_place_that_day_says_so(alice):
    account = wallet(alice)
    add_row(alice, account, LUNCH["merchant"], "-9.00", date(2026, 10, 23))
    found = proposals.draft(alice, "add_transaction", LUNCH, today=TODAY)
    assert found.preview["warnings"] == [
        f"That account already has {LUNCH['merchant']} for $9.00 on this day. Confirming adds a "
        "second one."
    ]


def test_a_confirmed_transaction_isnt_a_duplicate_of_itself(client, alice):
    account = wallet(alice)
    saved = propose(alice, "add_transaction", LUNCH)
    assert "warnings" not in saved.preview_data or not saved.preview_data["warnings"]
    client.force_login(alice)
    url = reverse("ai_proposal", kwargs={"pk": saved.pk})
    client.post(url, {"decision": "confirm"})
    assert Transaction.objects.filter(account=account, amount="-14.50").count() == 1
    assert "already has a transaction" not in client.get(url).content.decode()


def test_tweaking_a_transaction(client, alice):
    wallet(alice)
    saved = propose(alice, "add_transaction", LUNCH)
    jar = wallet(alice, name="Jar")
    linked = plaid_account(alice)
    form = proposals.tweak_form(saved)
    assert set(form.fields["account"].queryset) == {saved_account(saved), jar}
    assert linked not in form.fields["account"].queryset
    data = {
        "merchant": "Pho Tien",
        "direction": "spent",
        "amount": "16.00",
        "date": "2026-10-22",
        "category": "",
        "account": str(jar.pk),
    }
    form = proposals.tweak_form(saved, data)
    assert form.is_valid(), form.errors
    tweaked = proposals.tweak(alice, saved, form)
    assert tweaked.status == "pending"
    assert tweaked.summary == "Add “Pho Tien” to Jar: $16.00 spent on Oct 22, 2026"


def saved_account(saved):
    return Account.objects.get(pk=saved.args_data["account"])


def test_the_chat_adds_a_transaction_in_one_step(ai_user, fake_llm):
    wallet(ai_user)
    fake_llm.replies = [
        reply("", tool_calls=[RawToolCall("1", "add_transaction", json.dumps(LUNCH))]),
        reply("I've drafted your $14.50 lunch; confirm it to add it."),
    ]
    question = "I paid $14.50 cash for lunch at Pho Dau Bo yesterday"
    answer = chat.dry_run(ai_user, question, TODAY)
    offered = {tool["name"] for tool in fake_llm.calls[0][3].tools}
    assert "add_transaction" in offered
    assert [d.kind.name for d in answer.drafts] == ["add_transaction"]
    assert answer.unverified == []
    told = "".join(str(message) for message in fake_llm.calls[1][3].messages)
    assert "Pho Dau Bo" in told and "Wallet" not in told  # never an account's name


@pytest.mark.parametrize(
    ("question", "picked"),
    [
        ("I spent $12 cash on lunch", True),
        ("Log a haircut for $30", True),
        ("Add a transaction: coffee, $4", True),
        ("i just got $50 from tutoring", True),
        ("How much did I spend on dining?", False),
        ("What's my net worth?", False),
    ],
)
def test_words_that_bring_the_add_transaction_tool(question, picked):
    assert ("entries" in toolsets.from_words(question)) is picked
