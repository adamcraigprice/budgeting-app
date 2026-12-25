"""The proposal pages: the cards under a chat answer, the list, review, confirm, reject and
tweak, and another user's proposals staying out of reach. The model is `fake_llm`."""

import html
import json
from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.ai import proposals
from apps.ai.models import AIProposal, ProposalBundle, ProposalStatus
from apps.ai.providers import RawToolCall
from apps.budgets.models import Budget
from apps.core.models import AuditEvent
from apps.planning.models import RecurringExpense

from .conftest import reply
from .test_money_side_proposals import make_account
from .test_proposals import RENT, propose

pytestmark = pytest.mark.django_db

HTMX = {"HTTP_HX_REQUEST": "true"}


def text(response):
    return html.unescape(response.content.decode())


def test_a_chat_answer_shows_its_proposals(client, ai_user, fake_llm):
    fake_llm.replies = [
        reply(tool_calls=[RawToolCall("c1", "add_recurring_expense", json.dumps(RENT))]),
        reply("I've proposed your rent. Confirm it below."),
    ]
    client.force_login(ai_user)
    page = text(client.post(reverse("ai_chat"), {"message": "Rent is $795 until April"}, **HTMX))
    proposal = AIProposal.objects.get()
    assert "Add the expense “Rent”: $795.00 monthly" in page
    assert "$3,180.00 over 4 payments" in page
    assert "Waiting for you" in page
    assert reverse("ai_proposal", kwargs={"pk": proposal.pk}) in page
    assert reverse("ai_proposal_tweak", kwargs={"pk": proposal.pk}) in page
    assert 'name="back" value="chat"' in page
    page = text(client.get(proposal.conversation.get_absolute_url()))
    assert "1 proposal waiting</a>" in page and "Add the expense “Rent”" in page


def test_confirm_from_the_chat_goes_back_to_it(client, alice):
    proposal = propose(alice, "add_recurring_expense", RENT)
    from apps.ai.models import Conversation

    proposal.conversation = Conversation.objects.create(user=alice, title="Rent")
    proposal.save()
    client.force_login(alice)
    response = client.post(
        reverse("ai_proposal", kwargs={"pk": proposal.pk}), {"decision": "confirm", "back": "chat"}
    )
    assert response.url == proposal.conversation.get_absolute_url()
    expense = RecurringExpense.objects.get()
    assert expense.source == "ai" and expense.amount == Decimal("795.00")
    page = text(client.get(response.url))
    assert "Done: Add the expense “Rent”: $795.00 monthly." in page
    page = text(client.get(proposal.get_absolute_url()))
    assert "· Recorded in your history as a change by the AI." in page
    assert AuditEvent.objects.get(object_type="planning.recurringexpense").proposal == proposal


def test_review_page_confirm_and_reject(client, alice):
    proposal = propose(alice, "add_recurring_expense", RENT)
    url = reverse("ai_proposal", kwargs={"pk": proposal.pk})
    client.force_login(alice)
    page = text(client.get(url))
    assert "Nothing changes until you confirm" in page and "Payments by month" in page
    assert ">Confirm</button>" in page and ">Reject</button>" in page

    response = client.post(url, {"decision": "reject"})
    assert response.url == url
    page = text(client.get(url))
    assert "Rejected the proposal. Nothing changed." in page
    assert ">Confirm</button>" not in page
    response = client.post(url, {"decision": "confirm"})
    assert "already rejected" in text(client.get(response.url))
    assert not RecurringExpense.objects.exists()


def test_a_proposal_that_no_longer_fits_hides_confirm(client, alice):
    from apps.transactions.models import Category

    category = Category.objects.create(user=alice, name="Storage")
    proposal = propose(alice, "add_recurring_expense", {**RENT, "category": "Storage"})
    category.delete()
    client.force_login(alice)
    page = text(client.get(reverse("ai_proposal", kwargs={"pk": proposal.pk})))
    assert "This can't be applied as it is: Its category no longer exists." in page
    assert ">Confirm</button>" not in page and ">Reject</button>" in page


def test_list_shows_only_mine_pending_first(client, alice, bob):
    mine = propose(alice, "add_recurring_expense", RENT)
    done = propose(alice, "add_recurring_expense", {**RENT, "label": "Phone"})
    proposals.reject(alice, done)
    old = propose(alice, "add_recurring_expense", {**RENT, "label": "Gym"})
    AIProposal.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=30))
    propose(bob, "add_recurring_expense", {**RENT, "label": "Bob's storage", "category": ""})
    client.force_login(alice)
    page = text(client.get(reverse("ai_proposals")))
    assert page.index("“Rent”") < page.index("Decided") < page.index("“Phone”")
    assert "“Gym”" in page and "Expired" in page
    assert "Bob's storage" not in page
    assert reverse("ai_proposal", kwargs={"pk": mine.pk}) in page


def test_tweak_then_confirm(client, alice):
    proposal = propose(alice, "add_recurring_expense", RENT)
    url = reverse("ai_proposal_tweak", kwargs={"pk": proposal.pk})
    client.force_login(alice)
    page = text(client.get(url))
    assert 'value="Rent"' in page and 'value="795.00"' in page
    response = client.post(
        url,
        {"label": "Rent", "amount": "abc", "frequency": "monthly", "start_date": "2027-01-01"},
    )
    assert response.status_code == 200 and "Enter a number" in text(response)
    response = client.post(
        url,
        {
            "label": "Rent",
            "amount": "820.00",
            "frequency": "monthly",
            "start_date": "2027-01-01",
            "end_date": "2027-04-01",
        },
    )
    assert response.url == proposal.get_absolute_url()
    page = text(client.get(response.url))
    assert "Saved your changes" in page and "(changed by you)" in page and "$820.00" in page
    assert not RecurringExpense.objects.exists()
    client.post(response.url, {"decision": "confirm"})
    assert RecurringExpense.objects.get().amount == Decimal("820.00")
    response = client.get(url)
    assert response.url == proposal.get_absolute_url()
    assert "Only a pending proposal can be tweaked" in text(client.get(response.url))


def test_bob_cannot_reach_alices_proposal(client, alice, bob):
    proposal = propose(alice, "add_recurring_expense", RENT)
    client.force_login(bob)
    for name in ("ai_proposal", "ai_proposal_tweak"):
        url = reverse(name, kwargs={"pk": proposal.pk})
        assert client.get(url).status_code == 404
        assert client.post(url, {"decision": "confirm", **RENT}).status_code == 404
    proposal.refresh_from_db()
    assert proposal.status == ProposalStatus.PENDING and not proposal.tweaked
    assert not RecurringExpense.objects.exists()


# --- Bundles ---

COOP = {
    "label": "Co-op",
    "kind": "coop",
    "amount": "10000.00",
    "basis": "gross",
    "frequency": "monthly",
    "start_date": "2027-01-01",
    "end_date": "2027-04-30",
}


def bundle_of(user, *calls):
    drafts = []
    for name, arguments in calls:
        drafts.append(proposals.draft(user, name, arguments, drafts))
    return proposals.save(user, None, None, drafts)[0].bundle


def test_a_chat_answer_shows_one_bundle_with_the_savings_effect(client, ai_user, fake_llm):
    fake_llm.replies = [
        reply(
            tool_calls=[
                RawToolCall("c1", "add_income_period", json.dumps(COOP)),
                RawToolCall("c2", "add_recurring_expense", json.dumps(RENT)),
            ]
        ),
        reply("Proposed both. Confirm them below."),
    ]
    client.force_login(ai_user)
    page = text(
        client.post(
            reverse("ai_chat"),
            {"message": "New co-op Jan-April $10k/month pre-tax + $795 rent until April"},
            **HTMX,
        )
    )
    bundle = ProposalBundle.objects.get()
    assert "2 proposed changes" in page
    assert "Effect on projected savings" in page
    assert "Projected savings a month" in page and "Change over 12 months" in page
    assert "Jan 2027" in page and "Apr 2027" in page
    assert ">Confirm all 2</button>" in page and ">Reject all</button>" in page
    assert page.count(">Leave out</button>") == 2
    assert reverse("ai_proposal_bundle", kwargs={"pk": bundle.pk}) in page
    assert 'name="back" value="chat"' in page


def test_confirm_all_from_the_chat_applies_both_and_goes_back(client, alice):
    from apps.ai.models import Conversation
    from apps.planning.models import IncomePeriod

    bundle = bundle_of(alice, ("add_income_period", COOP), ("add_recurring_expense", RENT))
    bundle.conversation = Conversation.objects.create(user=alice, title="Co-op")
    bundle.save()
    client.force_login(alice)
    response = client.post(bundle.get_absolute_url(), {"decision": "confirm", "back": "chat"})
    assert response.url == bundle.conversation.get_absolute_url()
    assert IncomePeriod.objects.get().source == "ai"
    assert RecurringExpense.objects.get().source == "ai"
    page = text(client.get(response.url))
    assert "Done: Add income “Co-op”" in page and "Add the expense “Rent”" in page
    page = text(client.get(bundle.get_absolute_url()))
    assert "(when decided)" in page and "Confirm all" not in page


def test_leave_one_out_then_confirm_the_rest(client, alice):
    bundle = bundle_of(alice, ("add_income_period", COOP), ("add_recurring_expense", RENT))
    rent = bundle.proposals.get(tool="add_recurring_expense")
    client.force_login(alice)
    client.post(reverse("ai_proposal", kwargs={"pk": rent.pk}), {"decision": "reject"})
    page = text(client.get(bundle.get_absolute_url()))
    assert "(1 still waiting)" in page and ">Confirm</button>" in page
    assert ">Leave out</button>" not in page
    client.post(bundle.get_absolute_url(), {"decision": "confirm"})
    assert not RecurringExpense.objects.exists()
    assert AIProposal.objects.get(tool="add_income_period").status == ProposalStatus.CONFIRMED


def test_reject_all_and_the_list_groups_bundles(client, alice):
    bundle = bundle_of(alice, ("add_income_period", COOP), ("add_recurring_expense", RENT))
    waiting = bundle_of(alice, ("add_recurring_expense", {**RENT, "label": "Phone"}))
    client.force_login(alice)
    response = client.post(bundle.get_absolute_url(), {"decision": "reject"})
    assert "Rejected. Nothing changed." in text(client.get(response.url))
    assert {p.status for p in bundle.proposals.all()} == {ProposalStatus.REJECTED}
    page = text(client.get(reverse("ai_proposals")))
    assert page.index("“Phone”") < page.index("Decided") < page.index("“Co-op”")
    assert reverse("ai_proposal_bundle", kwargs={"pk": waiting.pk}) in page


def test_the_list_is_the_proposals_tab_with_one_empty_state(client, ai_user):
    client.force_login(ai_user)
    page = text(client.get(reverse("ai_proposals")))
    assert "<h1>Proposals</h1>" in page and "← Chat" not in page
    assert "never delete" not in page and "it can never move money" in page
    assert "No proposals waiting." in page
    assert f'<a class="button" href="{reverse("ai_chat")}">Open the chat</a>' in page
    assert "AI is off" not in page


def test_the_list_with_ai_off_says_so_and_keeps_what_is_waiting(client, alice):
    client.force_login(alice)
    page = text(client.get(reverse("ai_proposals")))
    assert "AI is off, so no new ones are made." in page
    assert f'href="{reverse("ai_settings")}">Open AI settings</a>' in page
    assert "No proposals waiting." not in page and "Waiting for you" not in page
    propose(alice, "add_recurring_expense", RENT)
    page = text(client.get(reverse("ai_proposals")))
    assert "AI is off" in page and "Waiting for you" in page and "“Rent”" in page


def test_proposal_pages_point_back_to_the_list(client, alice):
    proposal = propose(alice, "add_recurring_expense", RENT)
    client.force_login(alice)
    assert "← Proposals</a>" in text(client.get(proposal.get_absolute_url()))


def test_a_proposal_page_links_its_bundle(client, alice):
    bundle = bundle_of(alice, ("add_income_period", COOP), ("add_recurring_expense", RENT))
    client.force_login(alice)
    page = text(client.get(bundle.proposals.first().get_absolute_url()))
    assert "See all the changes proposed with this one" in page
    assert bundle.get_absolute_url() in page


def test_bob_cannot_reach_alices_bundle(client, alice, bob):
    bundle = bundle_of(alice, ("add_recurring_expense", RENT))
    client.force_login(bob)
    assert client.get(bundle.get_absolute_url()).status_code == 404
    assert client.post(bundle.get_absolute_url(), {"decision": "confirm"}).status_code == 404
    assert not RecurringExpense.objects.exists()


# --- What a card shows, and what it folds ---


def visible(page):
    """The page without what's folded away in it."""
    while (start := page.rfind("<details")) >= 0:
        page = page[:start] + page[page.index("</details>", start) + len("</details>") :]
    return page


def test_a_card_shows_the_change_and_one_number_and_folds_the_rest(client, alice):
    client.force_login(alice)
    bundle = bundle_of(alice, ("add_recurring_expense", RENT))
    whole = text(client.get(bundle.get_absolute_url()))
    page = visible(whole)
    assert "1 proposed change" not in whole  # its card says which
    change, number, confirm = (
        page.index(words)
        for words in (
            "Add the expense “Rent”: $795.00 monthly",
            "less a month",
            ">Confirm</button>",
        )
    )
    assert change < number < confirm < page.index(">Tweak</a>") < page.index(">Reject</button>")
    for folded in ("Projected savings by month", "Payments by month", "Projected savings is what"):
        assert folded in whole and folded not in page


def test_amounts_on_a_card_are_written_as_on_the_pages(client, alice):
    client.force_login(alice)
    bundle = bundle_of(alice, ("add_recurring_expense", RENT))
    page = text(client.get(bundle.get_absolute_url()))
    assert "−$" in page and "-$" not in page and " CAD<" not in page


# --- Correcting a change ---


BUDGET = {"category": "Dining", "amount": "250", "period": "monthly"}


def corrected(user, *calls):
    """A chat whose answers each proposed one of `calls`."""
    from apps.ai.models import Conversation

    chat = Conversation.objects.create(user=user, title="Budgets")
    return [
        proposals.save(user, chat, None, [proposals.draft(user, name, arguments)])[0]
        for name, arguments in calls
    ]


def test_a_corrected_change_takes_the_place_of_the_first(client, alice):
    client.force_login(alice)
    old, new = corrected(
        alice, ("set_category_budget", BUDGET), ("set_category_budget", {**BUDGET, "amount": "60"})
    )
    assert [p.pk for p in proposals.waiting(alice)] == [new.pk]
    # From a tab opened before the correction, either way of confirming it changes nothing.
    for url in (old.get_absolute_url(), old.bundle.get_absolute_url()):
        page = text(client.post(url, {"decision": "confirm"}, follow=True))
        assert "A later change in the chat took this one's place" in page
    assert not Budget.objects.exists()
    page = text(client.get(old.get_absolute_url()))
    assert "Replaced by" in page and reverse("ai_proposal", args=[new.pk]) in page
    assert ">Confirm</button>" not in page and ">Keep this one too</button>" in page


def test_a_change_replaced_by_mistake_comes_back(client, alice, bob):
    old, new = corrected(
        alice, ("set_category_budget", BUDGET), ("set_category_budget", {**BUDGET, "amount": "60"})
    )
    client.force_login(alice)
    said = "In place of: Set the Dining budget to $250.00 monthly"
    page = text(client.get(new.get_absolute_url()))
    assert said in page and ">Keep both</button>" in page
    url = reverse("ai_proposal", args=[old.pk])
    client.force_login(bob)
    assert client.post(url, {"decision": "restore"}).status_code == 404
    client.force_login(alice)
    assert "Both changes are waiting for you." in text(
        client.post(url, {"decision": "restore"}, follow=True)
    )
    assert {p.pk for p in proposals.waiting(alice)} == {old.pk, new.pk}
    assert said not in text(client.get(new.get_absolute_url()))
    proposals.reject(alice, new)  # one the user turned down themselves doesn't come back
    client.post(reverse("ai_proposal", args=[new.pk]), {"decision": "restore"})
    assert [p.pk for p in proposals.waiting(alice)] == [old.pk]


def test_another_change_replaces_nothing(alice):
    groceries = {**BUDGET, "category": "Groceries"}
    saved = corrected(alice, ("set_category_budget", BUDGET), ("set_category_budget", groceries))
    corrected(alice, ("set_category_budget", BUDGET))  # nor does one from another chat
    assert proposals.waiting(alice).count() == len(saved) + 1


LUNCH = {"direction": "spent", "amount": "17", "merchant": "Lunch", "date": "2026-10-24"}


def purchases(user, *changes):
    """The chat's purchases, each `LUNCH` with one of `changes`, and what still waits."""
    make_account(user, name="Wallet", type="other")
    calls = [("add_transaction", {**LUNCH, **change}) for change in changes]
    return corrected(user, *calls)


def waiting_like(user, *saved):
    return {p.pk for p in proposals.waiting(user)} == {p.pk for p in saved}


@pytest.mark.parametrize(
    "change",
    [
        {"amount": "16"},
        {"date": "2026-10-23"},
        {"merchant": "Subway"},
        {"merchant": "Subway", "date": "2026-10-23"},  # the model lost the corrected day
        {"amount": "16", "date": "2026-10-23"},
        {"direction": "received"},
    ],
)
def test_a_corrected_purchase_leaves_one_card(alice, change):
    old, new = purchases(alice, {}, change)
    assert waiting_like(alice, new)
    assert new.preview_data["replaces"]["id"] == str(old.pk)


@pytest.mark.parametrize(
    "change",
    [
        {"amount": "20", "merchant": "Walmart"},
        {"direction": "received", "merchant": "Sam's share"},
    ],
)
def test_another_purchase_replaces_nothing(alice, change):
    assert waiting_like(alice, *purchases(alice, {}, change))


@pytest.mark.parametrize(("minutes", "waiting"), [(-1, 2), (0, 1)])
def test_only_a_purchase_asked_for_the_same_day_is_corrected(alice, minutes, waiting):
    """Wednesday's coffee closed the card for Monday's (ISSUE-806). A day starts at midnight in
    Toronto, not in UTC."""
    [first] = purchases(alice, {})
    midnight = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    AIProposal.objects.filter(pk=first.pk).update(created_at=midnight + timedelta(minutes=minutes))
    draft = proposals.draft(alice, "add_transaction", {**LUNCH, "amount": "16"})
    [later] = proposals.save(alice, first.conversation, None, [draft])
    assert proposals.waiting(alice).count() == waiting
    assert ("replaces" in later.preview_data) == (waiting == 1)


def test_a_correction_goes_to_the_same_place_before_the_same_amount(alice):
    lunch, parking, corrected_lunch = purchases(
        alice, {}, {"amount": "16", "merchant": "Parking"}, {"amount": "16"}
    )
    assert waiting_like(alice, parking, corrected_lunch)


def test_what_the_user_kept_is_never_replaced(client, alice):
    """Correcting the second coffee took the first one away too (ISSUE-802)."""
    first, second = purchases(alice, {"amount": "4"}, {"amount": "6"})
    proposals.restore(alice, first)
    draft = proposals.draft(alice, "add_transaction", {**LUNCH, "amount": "7"})
    [third] = proposals.save(alice, first.conversation, None, [draft])
    assert waiting_like(alice, first, third)
    client.force_login(alice)
    page = text(client.get(third.get_absolute_url()))
    assert "In place of: Add “Lunch” to Wallet: $6.00" in page
    assert "You also kept: Add “Lunch” to Wallet: $4.00" in page
    # Tweaking one the user kept keeps it kept, and Keep both brings back the second.
    form = proposals.tweak_form(
        first, {**LUNCH, "amount": "5", "account": first.args_data["account"]}
    )
    assert form.is_valid(), form.errors
    proposals.tweak(alice, first, form)
    proposals.restore(alice, second)
    [fourth] = proposals.save(alice, first.conversation, None, [draft])
    assert waiting_like(alice, first, second, fourth)


def test_every_kind_says_what_it_is_about_with_its_own_fields():
    for kind in proposals.KINDS.values():
        assert set(kind.about) <= set(kind.fields), kind.name
