"""The chat's way to mark money moved between the user's own accounts (ISSUE-19): one propose
call, matched to accounts in Python, that never tells the AI an account's name."""

import json
from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.ai import chat, proposals, toolsets
from apps.ai.models import AIProposal, ProposalStatus
from apps.ai.providers import RawToolCall
from apps.banking import services as banking
from apps.core.audit import Actor
from apps.core.models import AuditEvent
from apps.core.timebudget import TimeBudget
from apps.transactions import services, transfers
from apps.transactions.models import Category, CategorySource, Transaction

from .conftest import reply

pytestmark = pytest.mark.django_db

TOOL = "set_own_account_matches"
# What the user asked, word for word, when the chat gave up on them.
QUESTION = (
    "I have made some etransfers from my BMO account to my CIBC account, please catagorise "
    "those etransfers into my CIBC account and an account money transfer and do the same with "
    "the outgoing money from BMO"
)


def row(account, amount, days_ago, merchant=None):
    sent = "sent" if amount.startswith("-") else "received"
    return services.create_transaction(
        Actor.for_user(account.user),
        account=account,
        merchant_name=merchant or f"E-transfer ({sent})",
        amount=Decimal(amount),
        date=timezone.localdate() - timedelta(days=days_ago),
    )


@pytest.fixture
def accounts(ai_user):
    actor = Actor.for_user(ai_user)
    return [
        banking.create_account(actor, name=f"{bank} Zebra", type="chequing", institution_name=bank)
        for bank in ("BMO", "CIBC", "Tangerine")
    ]


@pytest.fixture
def moved(accounts):
    """Two e-transfers from BMO to CIBC, one from Tangerine to CIBC, and one to a friend."""
    bmo, cibc, tangerine = accounts
    row(bmo, "-40.00", 3)
    return [
        (row(bmo, "-500.00", 9), row(cibc, "500.00", 9)),
        (row(bmo, "-80.00", 2), row(cibc, "80.00", 1)),
        (row(tangerine, "-25.00", 2), row(cibc, "25.00", 2)),
    ]


def test_the_question_that_broke_takes_two_calls(ai_user, moved, fake_llm):
    said = {"from_account": "BMO", "to_account": "CIBC"}
    fake_llm.replies = [
        reply(tool_calls=[RawToolCall("c1", TOOL, json.dumps(said))]),
        reply("I found 2 transfers. Confirm them below."),
    ]
    turn = chat.ask(ai_user, None, QUESTION, TimeBudget(200))
    first = fake_llm.calls[0][3]
    assert TOOL in [tool["name"] for tool in first.tools]  # offered without asking for it
    assert len(fake_llm.calls) == 2
    # The AI is told how many, never which accounts: "BMO" and "CIBC" are the user's own words.
    assert "Zebra" not in json.dumps([call[3].messages for call in fake_llm.calls])
    (proposal,) = turn.proposals
    assert proposal.summary.startswith("Mark 2 transfers between your own accounts, from BMO Zebra")
    proposals.confirm(ai_user, proposal)
    for out, into in moved[:2]:
        out.refresh_from_db()
        assert (out.transfer_pair, out.kind) == (into, "transfer")
        assert out.category_source == CategorySource.USER
    assert [pair.out for pair in transfers.possible(ai_user)] == [moved[2][0]]
    assert AuditEvent.objects.filter(proposal=proposal).count() >= 4


@pytest.mark.parametrize(
    "text",
    [
        QUESTION,
        "I moved money between my accounts, can you fix that",
        "mark my transfers",
        "those e-transfers are to myself",
    ],
)
def test_plain_ways_to_say_it_bring_the_tool(text):
    assert "transactions" in toolsets.from_words(text)


def test_the_preview_shows_the_user_the_accounts_and_the_model_a_count(ai_user, moved):
    found = proposals.draft(ai_user, TOOL, {})
    assert found.preview["rows"] == [["Transfers", "3, $605.00 in all"]]
    text, ends = found.preview["private_rows"][0]
    assert text.startswith("$80.00 on ") and ends == "BMO Zebra → CIBC Zebra"
    assert found.summary == found.model_summary == "Mark 3 transfers between your own accounts"
    assert "Zebra" not in json.dumps(found.tool_result())


@pytest.mark.parametrize(
    "arguments, message",
    [
        ({"from_account": "RBC"}, 'goes by "RBC"'),
        ({"from_account": "CIBC", "to_account": "BMO"}, "3 between other accounts are"),
        ({"from_account": "BMO", "to_account": "Tangerine"}, "Mark as a transfer"),
    ],
)
def test_errors_say_what_to_do_and_name_no_account(ai_user, moved, arguments, message):
    with pytest.raises(proposals.ProposalError, match=message) as error:
        proposals.draft(ai_user, TOOL, arguments)
    assert "Zebra" not in error.value.message


@pytest.fixture
def filed_as_pay(ai_user, moved):
    """The CIBC side of the first two, which the user once put in Pay themselves."""
    pay = Category.objects.get(user=ai_user, name="Pay")
    for _, into in moved[:2]:
        services.recategorize(Actor.for_user(ai_user), into, pay)
    return moved


def test_their_new_word_beats_the_category_they_once_picked(ai_user, filed_as_pay):
    assert len(transfers.possible(ai_user)) == 1  # the app alone still leaves those be
    found = proposals.draft(ai_user, TOOL, {"from_account": "BMO", "to_account": "CIBC"})
    assert found.preview["rows"] == [["Transfers", "2, $580.00 in all"]]
    assert found.preview["private_rows"][0][1] == "BMO Zebra → CIBC Zebra (now Pay)"
    assert "They leave the category they're in now: Pay." in found.preview["notes"]
    assert "Zebra" not in json.dumps(found.tool_result())
    (proposal,) = proposals.save(ai_user, None, None, [found])
    out, into = filed_as_pay[0]
    into.refresh_from_db()
    assert into.category.name == "Pay"  # nothing changes before Confirm
    proposals.confirm(ai_user, proposal)
    into.refresh_from_db()
    assert (into.kind, into.transfer_pair) == ("transfer", out)


def test_mark_my_transfers_leaves_what_they_categorized_themselves(ai_user, filed_as_pay):
    """Only transfers named by account, amount or day beat their own category (ISSUE-904)."""
    found = proposals.draft(ai_user, TOOL, {})
    assert found.values["transactions"] == list(filed_as_pay[2])
    services.mark_transfer(Actor.for_user(ai_user), *filed_as_pay[2])
    with pytest.raises(proposals.ProposalError) as error:
        proposals.draft(ai_user, TOOL, {})
    said = error.value.message
    assert "2 there are left out because the user put them in a category themselves" in said
    assert "1 there is marked as transfers already" in said
    assert proposals.draft(ai_user, TOOL, {"from_account": "BMO"}).preview["rows"] == [
        ["Transfers", "2, $580.00 in all"]
    ]


def test_one_transfer_is_found_by_its_amount_and_day(ai_user, filed_as_pay):
    out, into = filed_as_pay[0]
    found = proposals.draft(ai_user, TOOL, {"amount": "500.00", "date": out.date.isoformat()})
    assert [row.pk for row in found.values["transactions"]] == [out.pk, into.pk]
    with pytest.raises(proposals.ProposalError, match="1 for other amounts or days is waiting"):
        proposals.draft(ai_user, TOOL, {"amount": "12.00"})


def test_pay_is_never_taken_for_a_transfer(ai_user, accounts):
    bmo, cibc, _ = accounts
    row(bmo, "-900.00", 3, "E-transfer (sent)")
    row(cibc, "900.00", 3, "Payroll Acme")
    with pytest.raises(proposals.ProposalError, match="nothing there does"):
        proposals.draft(ai_user, TOOL, {"from_account": "BMO"})


def test_the_error_gives_the_real_reason(ai_user, accounts, moved):
    actor, asked = Actor.for_user(ai_user), {"from_account": "BMO", "to_account": "CIBC"}
    services.mark_transfer(actor, *moved[0])
    services.dismiss_transfer(actor, *moved[1])
    with pytest.raises(proposals.ProposalError) as error:
        proposals.draft(ai_user, TOOL, asked)
    said = error.value.message
    assert "1 there is marked as transfers already" in said
    assert "1 there is left out because the user once said Not a transfer" in said
    assert "aren't in the app" not in said
    bmo, cibc, _ = accounts
    row(bmo, "-60.00", 5), row(cibc, "60.00", 5), row(cibc, "60.00", 5)
    with pytest.raises(proposals.ProposalError, match="could go with more than one amount"):
        proposals.draft(ai_user, TOOL, {**asked, "amount": "60.00"})


def test_the_same_transfers_arent_proposed_twice(ai_user, moved):
    first = proposals.draft(ai_user, TOOL, {"from_account": "BMO"})
    with pytest.raises(proposals.ProposalError, match="covers both sides"):
        proposals.draft(ai_user, TOOL, {"to_account": "CIBC"}, [first])


def test_nobody_elses_transfers_are_found(bob, ai_user, moved):
    with pytest.raises(proposals.ProposalError, match="No matching amounts"):
        proposals.draft(bob, TOOL, {})


def saved(user):
    return proposals.save(user, None, None, [proposals.draft(user, TOOL, {})])[0]


def test_tweaking_leaves_out_the_ones_that_arent(client, ai_user, moved):
    proposal = saved(ai_user)
    client.force_login(ai_user)
    url = reverse("ai_proposal_tweak", args=[proposal.pk])
    page = client.get(url).content.decode()
    assert page.count('type="checkbox"') == 3 and "BMO Zebra" in page
    out, into = moved[0]
    client.post(url, {"transfers": [f"{out.pk}.{into.pk}"]})
    proposal.refresh_from_db()
    assert (proposal.status, proposal.tweaked) == (ProposalStatus.PENDING, True)
    proposals.confirm(ai_user, proposal)
    assert Transaction.objects.filter(transfer_pair__isnull=False).count() == 2
    assert "Keep at least one" in (
        client.post(reverse("ai_proposal_tweak", args=[saved(ai_user).pk]), {}).content.decode()
    )


def test_one_marked_since_is_skipped_and_all_marked_is_a_problem(ai_user, moved):
    proposal = saved(ai_user)
    actor = Actor.for_user(ai_user)
    services.mark_transfer(actor, *moved[0])
    assert proposals.present(proposal).shown_summary.startswith("Mark 2 transfers")
    transfers.mark(actor, transfers.possible(ai_user))
    assert proposals.present(AIProposal.objects.get()).problem == (
        "Those are already marked as transfers."
    )


def test_finding_transactions_in_the_account_the_user_names(ai_user, moved):
    today = timezone.localdate()
    data, _ = chat.run_tool(ai_user, "find_transactions", {"account": "my BMO"}, today)
    assert data["count"] == 3 and "Zebra" not in json.dumps(data)
    data, _ = chat.run_tool(ai_user, "find_transactions", {"account": "Scotia"}, today)
    assert data["error"].startswith("No account goes by that.")
