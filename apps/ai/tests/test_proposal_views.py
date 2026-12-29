"""The proposal pages: the cards under a chat answer, the list, review, confirm, reject and
tweak, and another user's proposals staying out of reach. The model is `fake_llm`."""

import html
import json
from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.ai import proposals, refs
from apps.ai.models import AIProposal, ProposalBundle, ProposalStatus
from apps.ai.providers import RawToolCall
from apps.budgets.models import Budget
from apps.core.audit import Actor
from apps.core.models import AuditEvent
from apps.planning.models import RecurringExpense
from apps.planning.tests.test_term_views import make_term
from apps.users.services import set_term_mode

from .conftest import reply
from .test_goal_proposals import make_goal
from .test_money_side_proposals import make_account
from .test_proposals import RENT, propose
from .test_refs import make_expense
from .test_trip_proposals import make_trip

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
    return [proposed(user, chat, name, arguments) for name, arguments in calls]


def proposed(user, chat, name, arguments):
    """Saves one, and checks that what the model hears of the chat's earlier cards beforehand
    (`about_earlier`) is what saving it then does."""
    draft = proposals.draft(user, name, arguments)
    told = proposals.about_earlier(user, chat, [draft]).get("earlier", "")
    [saved] = proposals.save(user, chat, None, [draft])
    marks = saved.preview_data
    assert ("stops waiting by itself" in told) == ("replaces" in marks)
    assert ("The user kept" in told) == ("also_kept" in marks)
    if "replaces" in marks:
        old = AIProposal.objects.get(pk=marks["replaces"]["id"])
        assert old.preview_data["told"] in told
    assert "differs" not in marks
    return saved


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


def test_an_old_change_kept_waits_its_seven_days_again(client, alice):
    """It said both were waiting, and the old one expired on the next page (ISSUE-906)."""
    old, new = corrected(
        alice, ("set_category_budget", BUDGET), ("set_category_budget", {**BUDGET, "amount": "60"})
    )
    now, days = timezone.now(), proposals.EXPIRY_DAYS
    AIProposal.objects.filter(pk=old.pk).update(created_at=now - timedelta(days=days + 1))
    client.force_login(alice)
    client.post(reverse("ai_proposal", args=[old.pk]), {"decision": "restore"})
    assert ">Confirm</button>" in text(client.get(old.get_absolute_url()))
    assert {p.pk for p in proposals.waiting(alice)} == {old.pk, new.pk}
    later = now + timedelta(days=days, minutes=5)
    assert not proposals.waiting(alice, later).exists()
    assert proposals.expire_stale(alice, later) == 2


def test_keeping_one_whose_correction_is_decided_doesnt_say_both_wait(client, alice):
    old, new = corrected(
        alice, ("set_category_budget", BUDGET), ("set_category_budget", {**BUDGET, "amount": "60"})
    )
    proposals.reject(alice, new)
    client.force_login(alice)
    url = reverse("ai_proposal", args=[old.pk])
    page = text(client.post(url, {"decision": "restore"}, follow=True))
    assert "This change is waiting for you again." in page and "Both changes" not in page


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
    later = proposed(alice, first.conversation, "add_transaction", {**LUNCH, "amount": "16"})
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
    seven = {**LUNCH, "amount": "7"}
    third = proposed(alice, first.conversation, "add_transaction", seven)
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
    fourth = proposed(alice, first.conversation, "add_transaction", seven)
    assert waiting_like(alice, first, second, fourth)


# --- What the answer said of an earlier card, when saving did something else (ISSUE-930) ---


def outrun(user, meanwhile, first, name, arguments):
    """The change after `first` in its chat, when `meanwhile(first)` happens between the model
    hearing of the earlier card and its answer being saved."""
    draft = proposals.draft(user, name, arguments)
    assert proposals.about_earlier(user, first.conversation, [draft])["earlier"]
    meanwhile(first)
    [saved] = proposals.save(user, first.conversation, None, [draft])
    return saved


def shown(client, proposal):
    client.force_login(proposal.user)
    return text(client.get(proposal.get_absolute_url()))


def confirmed(proposal):
    proposals.confirm(proposal.user, proposal)


def rejected(proposal):
    proposals.reject(proposal.user, proposal)


def past_midnight(proposal):
    yesterday = proposal.created_at - timedelta(days=1)
    AIProposal.objects.filter(pk=proposal.pk).update(created_at=yesterday)


def expired(proposal):
    long_ago = timezone.now() - timedelta(days=proposals.EXPIRY_DAYS, minutes=1)
    AIProposal.objects.filter(pk=proposal.pk).update(created_at=long_ago)
    proposals.expire_stale(proposal.user)


FIRST_LUNCH = "Add “Lunch” to Wallet: $17.00 spent on"
BOTH = "Confirming this adds a second one, so you'd have both."


@pytest.mark.parametrize("change", [{"amount": "16"}, {"merchant": "Subway"}])
def test_a_card_confirmed_before_the_answer_came_is_said_on_the_new_one(client, alice, change):
    [first] = purchases(alice, {})
    new = outrun(alice, confirmed, first, "add_transaction", {**LUNCH, **change})
    page = shown(client, new)
    line, buttons = page.index(f"Already confirmed: {FIRST_LUNCH}"), page.index(">Confirm</button>")
    assert line < page.index(BOTH) < buttons
    assert "In place of" not in page and "Confirming adds a second one" not in page  # said once
    confirmed(new)
    assert "Already confirmed" not in shown(client, new)


def test_a_change_confirmed_before_the_answer_came_is_changed_again(client, alice):
    [first] = corrected(alice, ("set_category_budget", BUDGET))
    sixty = {**BUDGET, "amount": "60"}
    page = shown(client, outrun(alice, confirmed, first, "set_category_budget", sixty))
    said = "Already confirmed: Set the Dining budget to $250.00 monthly. Confirming this changes it"
    assert said in page and "second one" not in page


def test_a_new_card_that_cant_be_confirmed_doesnt_say_what_confirming_does(client, alice):
    [first] = corrected(alice, ("add_category", {"name": "Hobbies"}))
    again = {"name": "Hobbies", "essential": True}
    page = shown(client, outrun(alice, confirmed, first, "add_category", again))
    assert "This can't be applied as it is" in page
    assert "Already confirmed: " in page and "second one" not in page


@pytest.mark.parametrize(("meanwhile", "said"), [(rejected, "rejected"), (expired, "expired")])
def test_a_card_that_came_to_nothing_before_the_answer_is_said_too(client, alice, meanwhile, said):
    [first] = purchases(alice, {})
    new = outrun(alice, meanwhile, first, "add_transaction", {**LUNCH, "amount": "16"})
    page = shown(client, new)
    assert f"Already {said}: {FIRST_LUNCH}" in page and "It changed nothing." in page
    assert BOTH not in page


def test_what_a_card_says_of_an_earlier_one_keeps_up_with_it(client, alice):
    """A turn that crosses midnight leaves both waiting; then the user decides."""
    [first] = purchases(alice, {})
    new = outrun(alice, past_midnight, first, "add_transaction", {**LUNCH, "amount": "16"})
    assert waiting_like(alice, first, new)
    waits = f"Still waiting too: {FIRST_LUNCH}"
    page = shown(client, new)
    assert waits in page and "Confirm both and you'd have both." in page
    form = proposals.tweak_form(new, {**LUNCH, "amount": "15", "account": new.args_data["account"]})
    assert form.is_valid(), form.errors
    proposals.tweak(alice, new, form)
    assert waits in shown(client, new)
    confirmed(first)
    page = shown(client, new)
    assert f"Already confirmed: {FIRST_LUNCH}" in page and BOTH in page and waits not in page


def test_one_replaced_by_another_answer_meanwhile_is_as_was_said(client, alice):
    [first] = purchases(alice, {})
    sixteen, fifteen = ({**LUNCH, "amount": amount} for amount in ("16", "15"))

    def another_answer(first):
        proposed(alice, first.conversation, "add_transaction", sixteen)

    new = outrun(alice, another_answer, first, "add_transaction", fifteen)
    page = shown(client, new)
    assert "In place of: Add “Lunch” to Wallet: $16.00" in page and "$17.00" not in page
    proposals.restore(alice, first)
    assert f"Still waiting too: {FIRST_LUNCH}" in shown(client, new)


def test_one_the_user_kept_and_confirmed_before_the_answer_came(client, alice):
    first, second = purchases(alice, {"amount": "4"}, {"amount": "6"})
    proposals.restore(alice, first)

    def confirm_the_first(_):
        confirmed(first)

    seven = {**LUNCH, "amount": "7"}
    page = shown(client, outrun(alice, confirm_the_first, second, "add_transaction", seven))
    assert "In place of: Add “Lunch” to Wallet: $6.00" in page
    assert "Already confirmed: Add “Lunch” to Wallet: $4.00" in page and "You also kept" not in page


def test_the_model_hears_nothing_of_another_users_chat(alice, bob):
    [first] = purchases(alice, {})
    make_account(bob, name="Wallet", type="other")
    draft = proposals.draft(bob, "add_transaction", {**LUNCH, "amount": "16"})
    assert proposals.about_earlier(bob, first.conversation, [draft]) == {}
    assert draft.earlier == []


RAISE = {"amount": "900", "from_date": "2099-01-01"}


def changes_to(user, tool, *changes):
    """The chat's changes to one saved thing, a `tool` proposal for each of `changes`."""
    if tool == "set_account_balance":
        make_account(user, name="Wallet", type="other")
        named = {"account": "Wallet"}
    elif tool == "update_account":
        make_account(user, name="Old jar", type="other")
        named = {"account": "Old jar"}
    else:
        thing = {
            "update_plan_item": lambda: make_expense(user, start_date="2026-01-01"),
            "update_goal": lambda: make_goal(user),
            "update_term": lambda: make_term(user),
            "update_trip": lambda: make_trip(user),
        }[tool]()
        named = {"ref": refs.ref(thing)}
    if tool == "update_term":
        set_term_mode(Actor.for_user(user), True)
    return corrected(user, *[(tool, {**named, **change}) for change in changes])


@pytest.mark.parametrize(
    ("tool", "first", "second"),
    [
        ("update_plan_item", RAISE, {"amount": "950", "from_date": "2099-07-01"}),
        ("update_plan_item", {"amount": "900"}, {"amount": "950", "from_date": "2099-07-01"}),
        ("update_plan_item", RAISE, {"category": "Dining"}),
        ("update_goal", {"target_amount": "9000"}, {"target_date": "2099-06-30"}),
        ("update_account", {"name": "Jar"}, {"include_in_net_worth": False}),
        (
            "set_account_balance",
            {"balance": "500", "date": "2026-10-01"},
            {"balance": "700", "date": "2026-10-15"},
        ),
        ("update_term", {"name": "Winter"}, {"end_date": "2027-05-15"}),
        ("update_trip", {"name": "Reading week"}, {"end_date": "2026-10-12"}),
    ],
)
def test_a_second_change_to_the_same_thing_leaves_both(alice, tool, first, second):
    """ "Rent is $900 from January", then "and $950 from July": the first was closed
    (ISSUE-909)."""
    assert waiting_like(alice, *changes_to(alice, tool, first, second))


@pytest.mark.parametrize(
    ("tool", "first", "second"),
    [
        ("update_plan_item", RAISE, {**RAISE, "amount": "950"}),
        ("update_plan_item", RAISE, {"amount": "950"}),  # the model lost the date
        ("update_plan_item", RAISE, {"amount": "900.00", "from_date": "2099-02-01"}),
        ("update_plan_item", {"amount": "900"}, RAISE),  # "from January, I mean"
        ("update_plan_item", RAISE, {**RAISE, "frequency": "biweekly"}),
        ("update_goal", {"target_date": "2099-05-31"}, {"target_date": "2099-06-30"}),
        ("update_goal", {"target_amount": "9000"}, {"target_amount": "9500"}),
        ("update_account", {"name": "Jar"}, {"name": "Cookie jar"}),
        ("set_account_balance", {"balance": "500"}, {"balance": "550"}),
        (
            "set_account_balance",
            {"balance": "500", "date": "2026-10-01"},
            {"balance": "500.00", "date": "2026-10-02"},
        ),
        ("update_term", {"end_date": "2027-05-15"}, {"end_date": "2027-05-20"}),
        ("update_trip", {"end_date": "2026-10-12"}, {"end_date": "2026-10-13"}),
    ],
)
def test_a_corrected_change_to_a_saved_thing_leaves_one_card(alice, tool, first, second):
    old, new = changes_to(alice, tool, first, second)
    assert waiting_like(alice, new)
    assert new.preview_data["replaces"]["id"] == str(old.pk)


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
def test_two_raises_can_be_confirmed_in_either_order(alice, order):
    """The first splits the item in two; the second is about the part that goes on after."""
    saved = changes_to(
        alice, "update_plan_item", RAISE, {"amount": "950", "from_date": "2099-07-01"}
    )
    for n in order:
        proposals.confirm(alice, saved[n])
    parts = RecurringExpense.objects.filter(user=alice).order_by("start_date")
    assert [(str(e.amount), str(e.start_date), str(e.end_date)) for e in parts] == [
        ("795.00", "2026-01-01", "2098-12-31"),
        ("900.00", "2099-01-01", "2099-06-30"),
        ("950.00", "2099-07-01", "None"),
    ]


def test_a_change_without_a_date_goes_for_the_part_split_off_since(alice):
    raise_, moved = changes_to(alice, "update_plan_item", RAISE, {"category": "Dining"})
    proposals.confirm(alice, raise_)
    assert "The part from Jan 1, 2099 changes too." in proposals.review(moved)[2]["notes"]
    proposals.confirm(alice, moved)
    parts = RecurringExpense.objects.filter(user=alice).order_by("start_date")
    assert [(str(e.amount), e.category.name) for e in parts] == [
        ("795.00", "Dining"),
        ("900.00", "Dining"),
    ]


def test_adjusting_one_change_keeps_it_apart_from_the_next(alice):
    """The form shows the account whole, but only its name was changed."""
    [renamed] = changes_to(alice, "update_account", {"name": "Jar"})
    form = proposals.tweak_form(
        renamed, {"name": "Cookie jar", "type": "other", "include_in_net_worth": "on"}
    )
    assert form.is_valid(), form.errors
    renamed = proposals.tweak(alice, renamed, form)
    left_out = {"account": "Old jar", "include_in_net_worth": False}
    draft = proposals.draft(alice, "update_account", left_out)
    [second] = proposals.save(alice, renamed.conversation, None, [draft])
    assert waiting_like(alice, renamed, second)
    assert renamed.summary.count("Cookie jar") == 1


def test_a_correction_goes_to_the_change_from_the_same_date(alice):
    january, july, corrected_january = changes_to(
        alice,
        "update_plan_item",
        RAISE,
        {"amount": "950", "from_date": "2099-07-01"},
        {"amount": "950", "from_date": "2099-01-01"},
    )
    assert waiting_like(alice, july, corrected_january)


def test_every_kind_says_what_it_is_about_with_its_own_fields():
    for kind in proposals.KINDS.values():
        assert {*kind.about, *kind.changes} <= set(kind.fields), kind.name
        assert not kind.starts or kind.starts in kind.fields, kind.name
        # A change to a saved thing says what it changes, or any later one would close it.
        assert kind.changes or kind.verb != "update" or kind.name == "update_category", kind.name
