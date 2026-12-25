"""Proposals in the assistant panel: Confirm, Confirm all and Reject post by htmx to
`/ai/panel/proposals/<pk>/` and `/ai/panel/bundles/<pk>/` and the panel comes back in place;
a confirm reloads the page behind (`HX-Refresh`); Tweak and deletes open the full page; and the
Assistant item's count of what's waiting. No AI is called."""

import html
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.ai import proposals, refs
from apps.ai.models import AIProposal, ChatMessage, Conversation, ProposalStatus, Suggestion
from apps.ai.views import DELETE_IN_PANEL, PANEL_CHAT
from apps.budgets.models import Budget
from apps.core.models import AuditEvent
from apps.planning.models import RecurringExpense
from apps.transactions.models import Category

from .test_proposals import RENT

pytestmark = pytest.mark.django_db

HTMX = {"HTTP_HX_REQUEST": "true"}
BUDGET = {"category": "Dining", "amount": "300", "period": "monthly"}


def text(response):
    return html.unescape(response.content.decode())


def gym(user):
    return RecurringExpense.objects.create(
        user=user,
        label="Gym membership",
        amount=Decimal("45.00"),
        frequency="monthly",
        start_date=date(2026, 1, 15),
    )


def panel_bundle(client, user, *calls):
    """A bundle under an answer in the chat the panel is showing (kept in the session)."""
    conversation = Conversation.objects.create(user=user, title="Changes")
    ChatMessage.objects.create(user=user, conversation=conversation, role="user", content="Q")
    message = ChatMessage.objects.create(
        user=user, conversation=conversation, role="assistant", content="Proposed below."
    )
    drafts = []
    for name, arguments in calls:
        drafts.append(proposals.draft(user, name, arguments, drafts))
    saved = proposals.save(user, conversation, message, drafts)
    client.force_login(user)
    session = client.session
    session[PANEL_CHAT] = str(conversation.pk)
    session.save()
    return saved[0].bundle, saved


def panel(client, page="budgets"):
    return text(client.get(reverse("ai_panel") + f"?from={page}", **HTMX))


# --- The cards in the panel ---


def test_the_panels_cards_post_by_htmx_and_deletes_link_to_their_page(client, ai_user):
    expense = gym(ai_user)
    bundle, saved = panel_bundle(
        client,
        ai_user,
        ("add_recurring_expense", RENT),
        ("set_category_budget", BUDGET),
        ("delete_item", {"ref": refs.ref(expense)}),
    )
    removing = next(p for p in saved if p.is_delete)
    rent = next(p for p in saved if p.tool == "add_recurring_expense")
    body = panel(client)
    bundle_url = reverse("ai_panel_bundle", kwargs={"pk": bundle.pk})
    # Confirm all and Reject all post to the panel's route; without htmx, to the bundle's page.
    assert body.count(f'hx-post="{bundle_url}" hx-target="#chat-panel" hx-swap="outerHTML"') == 2
    assert body.count(f'action="{reverse("ai_proposal_bundle", kwargs={"pk": bundle.pk})}"') == 2
    assert ">Confirm all 2</button>" in body and "Confirm all leaves out the deletes" in body
    # Leave out posts to the panel too; Tweak is a link to its full page.
    assert f'hx-post="{reverse("ai_panel_proposal", kwargs={"pk": rent.pk})}"' in body
    assert f'href="{reverse("ai_proposal_tweak", kwargs={"pk": rent.pk})}"' in body
    # The red delete card only opens its own page: no Confirm delete in the panel.
    assert 'class="proposal delete"' in body
    assert f'href="{removing.get_absolute_url()}">Review the delete</a>' in body
    assert ">Confirm delete</button>" not in body and ">Don't delete</button>" not in body
    assert reverse("ai_panel_proposal", kwargs={"pk": removing.pk}) not in body
    # The page's key goes with every decision, so the panel comes back for the same page.
    assert body.count('name="page" value="budgets"') >= 4


def test_the_full_chat_page_keeps_its_plain_forms(client, ai_user):
    _, saved = panel_bundle(client, ai_user, ("add_recurring_expense", RENT))
    body = text(client.get(saved[0].conversation.get_absolute_url()))
    assert "/ai/panel/bundles/" not in body and "/ai/panel/proposals/" not in body
    assert ">Confirm</button>" in body


def test_confirm_all_in_the_panel_applies_reloads_the_page_and_skips_the_delete(client, ai_user):
    expense = gym(ai_user)
    bundle, saved = panel_bundle(
        client,
        ai_user,
        ("add_recurring_expense", RENT),
        ("set_category_budget", BUDGET),
        ("delete_item", {"ref": refs.ref(expense)}),
    )
    response = client.post(
        reverse("ai_panel_bundle", kwargs={"pk": bundle.pk}),
        {"decision": "confirm", "page": "budgets"},
        **HTMX,
    )
    assert response.status_code == 200
    # The page behind reloads (dock.js reopens the panel), so the new rows show at once.
    assert response["HX-Refresh"] == "true"
    added = RecurringExpense.objects.exclude(pk=expense.pk).get()
    assert (added.label, added.source) == ("Rent", "ai")
    assert Budget.objects.get(user=ai_user).amount == Decimal("300.00")
    # Through the same service: audited as the AI, linked to its proposal.
    rent = next(p for p in saved if p.tool == "add_recurring_expense")
    assert AuditEvent.objects.get(object_type="planning.recurringexpense").proposal == rent
    # Confirm all never takes a delete.
    assert RecurringExpense.objects.filter(pk=expense.pk).exists()
    assert AIProposal.objects.get(tool="delete_item").status == ProposalStatus.PENDING
    # The reloaded page says what was done.
    page = text(client.get(reverse("budget_list")))
    assert "Done: Add the expense “Rent”" in page and "Dining" in page


def test_a_single_change_confirms_in_the_panel(client, ai_user):
    bundle, _ = panel_bundle(client, ai_user, ("add_recurring_expense", RENT))
    body = panel(client)
    assert ">Confirm</button>" in body
    response = client.post(
        reverse("ai_panel_bundle", kwargs={"pk": bundle.pk}), {"decision": "confirm"}, **HTMX
    )
    assert response["HX-Refresh"] == "true"
    assert RecurringExpense.objects.get().label == "Rent"


def test_reject_all_in_the_panel_swaps_the_panel_without_a_reload(client, ai_user):
    bundle, _ = panel_bundle(
        client, ai_user, ("add_recurring_expense", RENT), ("set_category_budget", BUDGET)
    )
    response = client.post(
        reverse("ai_panel_bundle", kwargs={"pk": bundle.pk}),
        {"decision": "reject", "page": "budgets"},
        **HTMX,
    )
    body = text(response)
    assert "HX-Refresh" not in response
    assert '<div id="chat-panel"' in body and "Rejected. Nothing changed." in body
    assert set(AIProposal.objects.values_list("status", flat=True)) == {ProposalStatus.REJECTED}
    assert not RecurringExpense.objects.exists() and not Budget.objects.exists()
    # The Assistant item's count is replaced in place: nothing waits now, so it's empty.
    assert '<small id="assistant-waiting" class="nav-waiting" hx-swap-oob="true"></small>' in body
    # No message is left behind for the next page.
    assert "Rejected" not in text(client.get(reverse("budget_list")))


def test_leave_out_in_the_panel_keeps_the_rest_waiting(client, ai_user):
    bundle, saved = panel_bundle(
        client, ai_user, ("add_recurring_expense", RENT), ("set_category_budget", BUDGET)
    )
    rent = next(p for p in saved if p.tool == "add_recurring_expense")
    response = client.post(
        reverse("ai_panel_proposal", kwargs={"pk": rent.pk}), {"decision": "reject"}, **HTMX
    )
    body = text(response)
    assert "HX-Refresh" not in response and "Left out. Nothing changed." in body
    assert AIProposal.objects.get(pk=rent.pk).status == ProposalStatus.REJECTED
    assert "(1 still waiting)" in body
    assert 'hx-swap-oob="true"><span class="nav-count" aria-hidden="true">1</span>' in body


def test_a_delete_is_never_confirmed_from_the_panel(client, ai_user):
    expense = gym(ai_user)
    _, saved = panel_bundle(client, ai_user, ("delete_item", {"ref": refs.ref(expense)}))
    response = client.post(
        reverse("ai_panel_proposal", kwargs={"pk": saved[0].pk}), {"decision": "confirm"}, **HTMX
    )
    assert "HX-Refresh" not in response and DELETE_IN_PANEL in text(response)
    assert RecurringExpense.objects.filter(pk=expense.pk).exists()
    assert AIProposal.objects.get().status == ProposalStatus.PENDING
    # Its own page still confirms it, one by one.
    client.post(saved[0].get_absolute_url(), {"decision": "confirm"})
    assert not RecurringExpense.objects.filter(pk=expense.pk).exists()


def test_a_second_press_of_confirm_isnt_an_error(client, ai_user):
    bundle, saved = panel_bundle(client, ai_user, ("add_recurring_expense", RENT))
    for name, pk in (("bundle", bundle.pk), ("proposal", saved[0].pk)):
        for _ in range(2):
            panel = client.post(
                reverse(f"ai_panel_{name}", kwargs={"pk": pk}), {"decision": "confirm"}, **HTMX
            )
        assert "You&#x27;ve already confirmed this." in panel.content.decode()
        assert "message error" not in panel.content.decode()
        page = client.post(
            reverse("ai_proposal" if name == "proposal" else "ai_proposal_bundle", args=[pk]),
            {"decision": "confirm"},
            follow=True,
        ).content.decode()
        assert "You&#x27;ve already confirmed this." in page and "message error" not in page
    assert RecurringExpense.objects.count() == 1


def test_a_decided_or_expired_proposal_shows_why_in_the_panel(client, ai_user):
    bundle, saved = panel_bundle(client, ai_user, ("add_recurring_expense", RENT))
    proposals.reject(ai_user, saved[0])
    response = client.post(
        reverse("ai_panel_proposal", kwargs={"pk": saved[0].pk}), {"decision": "confirm"}, **HTMX
    )
    assert "HX-Refresh" not in response and "already rejected" in text(response)

    bundle, saved = panel_bundle(client, ai_user, ("set_category_budget", BUDGET))
    AIProposal.objects.filter(pk=saved[0].pk).update(
        created_at=timezone.now() - timedelta(days=proposals.EXPIRY_DAYS + 1)
    )
    response = client.post(
        reverse("ai_panel_bundle", kwargs={"pk": bundle.pk}), {"decision": "confirm"}, **HTMX
    )
    assert "HX-Refresh" not in response
    assert "This waited more than 7 days, so it has expired." in text(response)
    assert not Budget.objects.exists() and not RecurringExpense.objects.exists()


def test_a_choice_other_than_confirm_or_reject_changes_nothing(client, ai_user):
    bundle, _ = panel_bundle(client, ai_user, ("add_recurring_expense", RENT))
    response = client.post(
        reverse("ai_panel_bundle", kwargs={"pk": bundle.pk}), {"decision": "apply"}, **HTMX
    )
    assert "Choose Confirm or Reject." in text(response) and "HX-Refresh" not in response
    assert AIProposal.objects.get().status == ProposalStatus.PENDING


def test_without_htmx_the_panels_routes_are_the_proposal_pages(client, ai_user):
    bundle, saved = panel_bundle(
        client, ai_user, ("add_recurring_expense", RENT), ("set_category_budget", BUDGET)
    )
    rent = next(p for p in saved if p.tool == "add_recurring_expense")
    url = reverse("ai_panel_proposal", kwargs={"pk": rent.pk})
    assert "Nothing changes until you confirm" in text(client.get(url))
    response = client.post(url, {"decision": "reject"})
    assert response.status_code == 302 and response.url == rent.get_absolute_url()
    response = client.post(
        reverse("ai_panel_bundle", kwargs={"pk": bundle.pk}),
        {"decision": "confirm", "back": "chat"},
    )
    assert response.url == bundle.conversation.get_absolute_url()
    assert Budget.objects.filter(user=ai_user).exists()
    assert not RecurringExpense.objects.exists()


def test_the_panels_routes_need_a_login(client, alice):
    bundle, saved = panel_bundle(client, alice, ("add_recurring_expense", RENT))
    client.logout()
    for url in (
        reverse("ai_panel_bundle", kwargs={"pk": bundle.pk}),
        reverse("ai_panel_proposal", kwargs={"pk": saved[0].pk}),
    ):
        response = client.post(url, {"decision": "confirm"}, **HTMX)
        # Reloads the page, which goes to sign-in (SignedOutHtmxMiddleware).
        assert response.status_code == 204 and response["HX-Refresh"] == "true"
    assert AIProposal.objects.get().status == ProposalStatus.PENDING


# --- The Assistant item's count ---


def suggest(user):
    from apps.banking.models import Account
    from apps.transactions.models import Transaction

    account = Account.objects.create(user=user, name="Chequing", type="chequing")
    row = Transaction.objects.create(
        user=user,
        account=account,
        date="2026-10-01",
        amount="-12.50",
        merchant_name="Pizza Nova",
        kind="expense",
    )
    return Suggestion.objects.create(
        user=user,
        transaction=row,
        category=Category.objects.get(user=user, name="Dining"),
        merchant_name="Pizza Nova",
    )


def count_on(client, url_name="budget_list"):
    return text(client.get(reverse(url_name)))


def test_the_assistant_item_counts_proposals_and_suggestions_waiting(client, ai_user, bob):
    panel_bundle(client, ai_user, ("add_recurring_expense", RENT), ("set_category_budget", BUDGET))
    suggest(ai_user)
    # Another user's and an expired proposal don't count.
    panel_bundle(client, bob, ("add_recurring_expense", RENT))
    suggest(bob)
    _, old = panel_bundle(client, ai_user, ("add_recurring_expense", {**RENT, "label": "Old"}))
    AIProposal.objects.filter(pk=old[0].pk).update(
        created_at=timezone.now() - timedelta(days=proposals.EXPIRY_DAYS + 1)
    )
    client.force_login(ai_user)
    body = count_on(client)
    assert (
        '<small id="assistant-waiting" class="nav-waiting"><span class="nav-count" '
        'aria-hidden="true">3</span><span class="visually-hidden"> (3 waiting)</span></small>'
    ) in body
    # One nav: the sidebar and, under 900px, the bottom bar.
    assert body.count('id="assistant-waiting"') == 1
    # The chat pages have no panel but still show the count.
    assert "(3 waiting)" in count_on(client, "ai_chat")


def test_the_count_is_hidden_at_zero_and_absent_with_ai_off(client, ai_user, bob):
    client.force_login(ai_user)
    body = count_on(client)
    assert '<small id="assistant-waiting" class="nav-waiting"></small>' in body
    assert "waiting)" not in body
    panel_bundle(client, bob, ("add_recurring_expense", RENT))
    client.force_login(bob)
    body = count_on(client)
    assert 'id="assistant-waiting"' not in body


def test_the_count_is_three_queries_with_ai_on(rf, ai_user, django_assert_num_queries):
    from apps.ai.context_processors import assistant

    request = rf.get(reverse("budget_list"))
    request.user = ai_user
    with django_assert_num_queries(3):
        found = assistant(request)
    assert found == {"dock": True, "assistant_waiting": 0}
