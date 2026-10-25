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
from apps.ai.models import AIProposal, ProposalStatus
from apps.ai.providers import RawToolCall
from apps.core.models import AuditEvent
from apps.planning.models import RecurringExpense

from .conftest import reply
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
    assert "1 waiting" in page and "Add the expense “Rent”" in page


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
