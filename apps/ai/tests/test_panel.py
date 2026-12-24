"""The assistant panel: the Ask button base.html draws on every page with AI on, and
`/ai/panel/`, the same chat loaded into the panel by htmx, kept in the session. The model is
`fake_llm`."""

import html

import pytest
from django.urls import reverse

from apps.ai import chat, toolsets
from apps.ai.models import Conversation, PendingTurn
from apps.ai.views import PANEL_CHAT

from .conftest import reply
from .test_chat_views import _waiting_turn, conversation_for

pytestmark = pytest.mark.django_db

HTMX = {"HTTP_HX_REQUEST": "true"}
PANEL = "/ai/panel/"


def text(response):
    return html.unescape(response.content.decode())


def offered(fake_llm, call=0):
    return [tool["name"] for tool in fake_llm.calls[call][3].tools]


# --- The Ask button and the panel's shell (base.html) ---


@pytest.mark.parametrize(
    ("url_name", "page"),
    [
        ("home", "home"),
        ("transaction_list", "transactions"),
        ("budget_list", "budgets"),
        ("insights", "insights"),
        ("trends", "trends"),
        ("plan", "plan"),
        ("goal_list", "goals"),
        ("fund_list", "goals"),
        ("recurring", "recurring"),
        ("runway", "runway"),
        ("scenarios", "scenarios"),
        ("trip_list", "trips"),
        ("contribution_room", "room"),
        ("account_list", "accounts"),
        ("net_worth", "net_worth"),
        ("import_list", "imports"),
        ("plaid_connections", "connections"),
        ("category_list", "categories"),
        ("label_list", "labels"),
    ],
)
def test_every_section_has_the_ask_button_with_its_page_key(client, ai_user, url_name, page):
    client.force_login(ai_user)
    body = text(client.get(reverse(url_name)))
    assert page in toolsets.PAGES
    # Without JS the button is a plain link to the Assistant page, carrying only the key.
    assert f'href="/ai/chat/?from={page}" data-dock-ask' in body
    assert f'hx-get="{PANEL}?from={page}" hx-trigger="intersect once"' in body
    assert '<aside id="assistant-dock" class="dock" aria-labelledby="dock-title"' in body
    assert 'x-data="dock"' in body and "js/dock.js" in body and "js/chat.js" in body
    # The panel is closed until dock.js opens it, and holds no chat until htmx loads one.
    assert 'tabindex="-1" hidden' in body and 'id="chat-panel"' not in body


@pytest.mark.parametrize("url_name", ["settings", "ai_settings", "your_data"])
def test_settings_pages_offer_help_with_the_app(client, ai_user, url_name):
    client.force_login(ai_user)
    body = text(client.get(reverse(url_name)))
    assert 'href="/ai/chat/?from=settings" data-dock-ask' in body
    panel = client.get(f"{PANEL}?from=settings", headers={"HX-Request": "true"})
    assert "How do I switch AI keys?" in panel.content.decode()


@pytest.mark.parametrize("url_name", ["mfa_index", "ai_proposals", "ai_activity"])
def test_pages_without_a_key_still_have_the_button(client, ai_user, url_name):
    client.force_login(ai_user)
    body = text(client.get(reverse(url_name)))
    assert 'href="/ai/chat/" data-dock-ask' in body
    assert f'hx-get="{PANEL}" hx-trigger="intersect once"' in body


def test_no_button_with_ai_off(client, alice):
    client.force_login(alice)
    for url_name in ("home", "budget_list", "settings"):
        body = text(client.get(reverse(url_name)))
        assert "data-dock-ask" not in body and "assistant-dock" not in body
        assert "js/dock.js" not in body and 'x-data="dock"' not in body


def test_no_button_on_the_chat_pages(client, ai_user, fake_llm):
    # They hold the chat already: one #chat-panel a page.
    client.force_login(ai_user)
    conversation = conversation_for(ai_user)
    _waiting_turn(client, ai_user, fake_llm)
    turn = PendingTurn.objects.get()
    for url in (
        reverse("ai_chat"),
        conversation.get_absolute_url(),
        reverse("ai_chat_delete", kwargs={"pk": conversation.pk}),
        reverse("ai_chat_turn", kwargs={"pk": turn.pk}),
    ):
        body = text(client.get(url))
        assert "data-dock-ask" not in body and "assistant-dock" not in body, url
        assert body.count('id="chat-panel"') <= 1


def test_no_button_on_the_plaid_link_pages(client, ai_user):
    # They run under their own CSP.
    from tests.test_cross_user_access import make_plaid_item

    client.force_login(ai_user)
    item = make_plaid_item(ai_user)
    credentials = item.credentials
    for url in (
        reverse("plaid_link", kwargs={"pk": credentials.pk}),
        reverse("plaid_reconnect", kwargs={"pk": item.pk}),
    ):
        response = client.get(url)
        assert response.status_code == 200
        assert "data-dock-ask" not in text(response) and "assistant-dock" not in text(response)


def test_signed_out_pages_have_no_button(client):
    body = text(client.get(reverse("account_login")))
    assert "data-dock-ask" not in body and "assistant-dock" not in body


# --- /ai/panel/ ---


def test_the_empty_panel_offers_the_sections_starters(client, ai_user):
    client.force_login(ai_user)
    body = text(client.get(PANEL + "?from=budgets", **HTMX))
    assert body.lstrip().startswith('<div id="chat-panel"') and "<html" not in body
    for starter in toolsets.STARTERS["spending"]:
        # A starter is a plain button that fills the box: it posts nothing by itself.
        assert f'<button type="button" class="small" data-starter="{starter}"' in body
    assert body.count("data-starter=") == len(toolsets.STARTERS["spending"])
    assert 'name="message" value=' not in body
    assert f'hx-post="{PANEL}" hx-target="#chat-panel"' in body
    assert '<input type="hidden" name="page" value="budgets">' in body
    assert '<a href="/ai/chat/?from=budgets">Open full page</a>' in body
    assert "New chat" not in body  # nothing to leave yet
    assert chat.INVESTMENT_NOTE in body and "<details" not in body

    plan = text(client.get(PANEL + "?from=runway", **HTMX))
    assert toolsets.STARTERS["plan"][0] in plan
    # A key the app doesn't know is dropped, never passed on.
    unknown = text(client.get(PANEL + "?from=<b>nope", **HTMX))
    assert "nope" not in unknown and toolsets.STARTERS["home"][0] in unknown
    assert '<a href="/ai/chat/">Open full page</a>' in unknown


def test_a_question_starts_a_chat_kept_for_the_session(client, ai_user, fake_llm):
    fake_llm.replies = [reply("You have $0.00 left.")]
    client.force_login(ai_user)
    response = client.post(PANEL, {"message": "How am I doing?", "page": "goals"}, **HTMX)
    conversation = Conversation.objects.get(user=ai_user)
    body = text(response)
    # The page behind keeps its URL, and the panel keeps posting to itself.
    assert "HX-Push-Url" not in response
    assert body.lstrip().startswith('<div id="chat-panel"') and "You have $0.00 left." in body
    assert f'hx-post="{PANEL}" hx-target="#chat-panel"' in body
    assert conversation.get_absolute_url() + '"' not in body.replace(
        f'<a href="{conversation.get_absolute_url()}">Open full page</a>', ""
    )
    assert f'<a href="{conversation.get_absolute_url()}">Open full page</a>' in body
    assert f'hx-post="{reverse("ai_panel_new")}"' in body and "New chat" in body
    assert client.session[PANEL_CHAT] == str(conversation.pk)
    # The page's key picked its toolset first, as ?from= does on the chat page.
    assert "get_goals_and_funds" in offered(fake_llm)

    # Another page, the same session: the panel shows that chat and carries it on.
    again = text(client.get(PANEL + "?from=budgets", **HTMX))
    assert "How am I doing?" in again and "You have $0.00 left." in again
    assert "data-starter" not in again
    client.post(PANEL, {"message": "And last month?", "page": "budgets"}, **HTMX)
    assert Conversation.objects.filter(user=ai_user).count() == 1
    assert conversation.messages.count() == 4


def test_an_open_chat_leaves_the_room_to_the_answer(client, ai_user):
    """On a phone the answer had a third of the screen: the notes fold, and the question box is
    one line with its button beside it (app.css makes it grow)."""
    client.force_login(ai_user)
    session = client.session
    session[PANEL_CHAT] = str(conversation_for(ai_user).pk)
    session.save()
    body = text(client.get(PANEL, **HTMX))
    messages, rest = body.split('<div class="chat-scroll">')[1].split('id="chat-form"')
    assert "You spent $45.67." in messages
    box, notes = rest.split('<details class="chat-notes note">')
    assert 'rows="1"' in box and 'aria-label="Ask"' in box
    assert "<summary>Education only, not financial advice</summary>" in notes
    assert chat.INVESTMENT_NOTE in notes and "Don't type names" in notes


def test_new_chat_forgets_the_panels_chat_and_keeps_it_on_the_assistant_page(client, ai_user):
    client.force_login(ai_user)
    conversation = conversation_for(ai_user)
    session = client.session
    session[PANEL_CHAT] = str(conversation.pk)
    session.save()
    assert "You spent $45.67." in text(client.get(PANEL, **HTMX))

    body = text(client.post(reverse("ai_panel_new"), {"page": "plan"}, **HTMX))
    assert body.lstrip().startswith('<div id="chat-panel"')
    assert "You spent $45.67." not in body and toolsets.STARTERS["plan"][0] in body
    assert PANEL_CHAT not in client.session
    assert Conversation.objects.filter(pk=conversation.pk).exists()
    assert client.get(reverse("ai_panel_new")).status_code == 405


def test_a_deleted_chat_is_forgotten(client, ai_user):
    client.force_login(ai_user)
    conversation = conversation_for(ai_user)
    session = client.session
    session[PANEL_CHAT] = str(conversation.pk)
    session.save()
    conversation.delete()
    body = text(client.get(PANEL, **HTMX))
    assert "data-starter" in body and PANEL_CHAT not in client.session
    session = client.session
    session[PANEL_CHAT] = "not-a-uuid"
    session.save()
    assert client.get(PANEL, **HTMX).status_code == 200 and PANEL_CHAT not in client.session


def test_another_users_chat_in_the_session_never_loads(client, ai_user, bob, fake_llm):
    theirs = conversation_for(bob, "Bob's question", "Bob's answer")
    fake_llm.replies = [reply("Yours.")]
    client.force_login(ai_user)
    session = client.session
    session[PANEL_CHAT] = str(theirs.pk)
    session.save()
    body = text(client.get(PANEL, **HTMX))
    assert "Bob's" not in body and "data-starter" in body
    assert PANEL_CHAT not in client.session

    session = client.session
    session[PANEL_CHAT] = str(theirs.pk)
    session.save()
    body = text(client.post(PANEL, {"message": "Mine?"}, **HTMX))
    assert "Bob's" not in body and "Yours." in body
    mine = Conversation.objects.get(user=ai_user)
    assert client.session[PANEL_CHAT] == str(mine.pk)
    assert theirs.messages.count() == 2
    # Bob's chat never reached the model either.
    assert "Bob's" not in str(fake_llm.calls[0][3].messages)


def test_a_refused_question_keeps_the_text_in_the_panel(client, ai_user, fake_llm):
    client.force_login(ai_user)
    question = "Was card 4111 1111 1111 1111 charged?"
    response = client.post(PANEL, {"message": question, "page": "budgets"}, **HTMX)
    body = text(response)
    assert body.lstrip().startswith('<div id="chat-panel"') and question in body
    assert f'hx-post="{PANEL}"' in body and 'role="alert"' in body
    assert not fake_llm.calls and not Conversation.objects.exists()
    assert PANEL_CHAT not in client.session


def test_ai_off_panel_says_so(client, alice, fake_llm):
    client.force_login(alice)
    body = text(client.get(PANEL, **HTMX))
    assert "AI is off" in body and "data-starter" not in body
    client.post(PANEL, {"message": "Hello?"}, **HTMX)
    assert not fake_llm.calls


def test_without_htmx_the_panel_is_the_assistant_page(client, ai_user, fake_llm):
    client.force_login(ai_user)
    response = client.get(PANEL + "?from=budgets")
    assert response.status_code == 302 and response.url == "/ai/chat/?from=budgets"
    assert client.get(PANEL + "?from=nope").url == "/ai/chat/"
    conversation = conversation_for(ai_user)
    session = client.session
    session[PANEL_CHAT] = str(conversation.pk)
    session.save()
    assert client.get(PANEL).url == conversation.get_absolute_url()
    fake_llm.replies = [reply("Done.")]
    response = client.post(PANEL, {"message": "More?"})
    assert response.status_code == 302 and response.url == conversation.get_absolute_url()
    assert client.post(reverse("ai_panel_new")).url == "/ai/chat/"


def test_needs_a_login(client):
    for url in (PANEL, reverse("ai_panel_new")):
        # Nothing but "reload the page", which goes to sign-in (SignedOutHtmxMiddleware).
        for response in (client.get(url, **HTMX), client.post(url, {"message": "Hi"}, **HTMX)):
            assert response.status_code == 204 and not response.content
            assert response["HX-Refresh"] == "true"
        assert client.get(url).status_code == 302


# --- Waiting on the provider's rate limit, in the panel ---


def test_a_waiting_turn_resumes_and_cancels_through_the_panels_route(client, ai_user, fake_llm):
    from django.core.cache import cache

    from apps.ai.providers import RawToolCall

    from .test_chat_views import _tight

    fake_llm.replies = [
        _tight(reply(tool_calls=[RawToolCall("c1", "get_accounts", "{}")])),
        reply("Your net worth is $0.00."),
    ]
    client.force_login(ai_user)
    response = client.post(PANEL, {"message": "What's my net worth?", "page": "home"}, **HTMX)
    body = text(response)
    pending = PendingTurn.objects.get(user=ai_user)
    turn_url = reverse("ai_panel_turn", kwargs={"pk": pending.pk})
    assert "Waiting for the AI provider's rate limit" in body
    assert f'hx-post="{turn_url}" hx-vals=\'{{"page": "home"}}\' hx-trigger="load delay:' in body
    assert reverse("ai_chat_turn", kwargs={"pk": pending.pk}) not in body
    assert "New chat" in body  # a way out of a long wait
    # Another page's panel shows it still waiting.
    assert "Waiting for the AI provider's rate limit" in text(client.get(PANEL, **HTMX))

    # Cancel puts the question back in the panel's box.
    cancelled = client.post(turn_url, {"action": "cancel", "page": "home"}, **HTMX)
    body = text(cancelled)
    assert "HX-Push-Url" not in cancelled and not PendingTurn.objects.exists()
    assert ">What's my net worth?</textarea>" in body and f'hx-post="{PANEL}"' in body

    # A resume answers in the panel and keeps the chat for the session.
    cache.clear()
    fake_llm.calls.clear()
    fake_llm.replies = [
        _tight(reply(tool_calls=[RawToolCall("c1", "get_accounts", "{}")])),
        reply("Your net worth is $0.00."),
    ]
    client.post(PANEL, {"message": "What's my net worth?"}, **HTMX)
    pending = PendingTurn.objects.get(user=ai_user)
    cache.clear()  # the limit has refilled
    turn_url = reverse("ai_panel_turn", kwargs={"pk": pending.pk})
    answered = client.post(turn_url, {"action": "resume"}, **HTMX)
    body = text(answered)
    conversation = Conversation.objects.get(user=ai_user)
    assert "HX-Push-Url" not in answered and "Your net worth is $0.00." in body
    assert f'hx-post="{PANEL}"' in body
    assert client.session[PANEL_CHAT] == str(conversation.pk)


def test_another_users_waiting_turn_is_not_found(client, ai_user, bob, fake_llm):
    _waiting_turn(client, ai_user, fake_llm, **HTMX)
    pending = PendingTurn.objects.get(user=ai_user)
    url = reverse("ai_panel_turn", kwargs={"pk": pending.pk})
    client.force_login(bob)
    assert client.get(url).status_code == 404
    assert client.post(url, {"action": "cancel"}, **HTMX).status_code == 404
    assert client.post(url, {"action": "resume"}, **HTMX).status_code == 404
    assert PendingTurn.objects.filter(pk=pending.pk).exists() and len(fake_llm.calls) == 1
