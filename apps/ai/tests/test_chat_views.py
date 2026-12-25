"""The chat pages: a new chat, a conversation (htmx and plain posts), delete, the nav item, and
the AI activity page's chat filter. The model is `fake_llm`."""

import html
import re
from datetime import date

import pytest
from django.urls import reverse

from apps.ai import chat
from apps.ai.models import AISettings, CallStatus, ChatMessage, Conversation, LLMCallLog
from apps.ai.providers import RawToolCall

from .conftest import reply

pytestmark = pytest.mark.django_db

HTMX = {"HTTP_HX_REQUEST": "true"}


def text(response):
    return html.unescape(response.content.decode())


def conversation_for(user, question="How much on dining?", answer="You spent $45.67."):
    conversation = Conversation.objects.create(user=user, title=question)
    ChatMessage.objects.create(user=user, conversation=conversation, role="user", content=question)
    ChatMessage.objects.create(
        user=user, conversation=conversation, role="assistant", content=answer
    )
    return conversation


def test_the_page_around_a_new_chat_follows_its_first_answer(client, ai_user, fake_llm):
    """It kept the heading "Chat" with no New chat button until a reload (ISSUE-420)."""
    client.force_login(ai_user)
    fake_llm.replies = [reply("You spent $45.67.")]
    asked = {"message": "How much on dining?"}
    page = text(client.post(reverse("ai_chat"), asked, **HTMX))
    chat_url = Conversation.objects.get(user=ai_user).get_absolute_url()
    for part in ("chat-head", "chat-list", "chat-foot", "assistant-waiting"):
        assert re.search(rf'id="{part}"[^>]* hx-swap-oob="true"', page), part
    assert "<h1>How much on dining?</h1>" in page and ">New chat</a>" in page
    assert f'href="{chat_url}" aria-current="page">How much on dining?</a>' in page
    # The page itself has each part once, and the panel on other pages has none of them.
    assert "hx-swap-oob" not in text(client.get(chat_url))
    dock = text(client.post(reverse("ai_panel"), asked, headers={"HX-Request": "true"}))
    assert "You spent $45.67." in dock and 'id="chat-head"' not in dock


def test_ai_off_points_to_settings(client, alice):
    client.force_login(alice)
    page = text(client.get(reverse("ai_chat")))
    assert "AI is off" in page and reverse("ai_settings") in page
    assert ">Open AI settings</a>" in page and "The chat answers questions" in page
    assert 'id="chat-form"' not in page
    assert chat.INVESTMENT_NOTE in page


def test_ai_off_still_lists_old_chats(client, alice):
    conversation = conversation_for(alice, question="Old one?")
    client.force_login(alice)
    page = text(client.get(reverse("ai_chat")))
    assert "AI is off" in page and "Old one?" in page
    assert reverse("ai_chat_delete", kwargs={"pk": conversation.pk}) in page


def test_new_chat_page(client, ai_user):
    client.force_login(ai_user)
    page = text(client.get(reverse("ai_chat")))
    assert 'id="chat-form"' in page and "How much did I spend on dining this month?" in page
    assert (
        "Education only, not financial advice." in page
        and "It proposes and you confirm, deletes one at a time, and it can never move money"
        in page
    )
    assert "never delete" not in page
    # one header: the tab's name, and no links the tab row already has
    assert "<h1>Chat</h1>" in page and "New chat</a>" not in page
    assert ">AI activity</a>" not in page and "← " not in page
    assert "No chats yet." in page
    assert "kept, encrypted, until you delete them" in page
    # the sidebar item
    assert '<a href="/ai/chat/" aria-current="page"><svg class="icon"' in page
    # with AI on, followed by its count of what's waiting (empty at zero)
    assert (
        '<span>Assistant</span><small id="assistant-waiting" class="nav-waiting"></small></a>'
        in page
    )


def test_an_open_chat_puts_its_messages_first(client, ai_user):
    conversation = Conversation.objects.create(user=ai_user, title="Groceries this month")
    ChatMessage.objects.create(
        user=ai_user, conversation=conversation, role="user", content="How much on groceries?"
    )
    client.force_login(ai_user)
    page = text(client.get(conversation.get_absolute_url()))
    assert "<h1>Groceries this month</h1>" in page and "New chat</a>" in page
    # the introduction is for a new chat; the disclaimer is always there, under the messages
    assert "it can never move money" not in page
    assert page.index("How much on groceries?") < page.index("Education only, not financial")


def test_a_plain_post_starts_a_chat_and_redirects(client, ai_user, fake_llm):
    fake_llm.replies = [
        reply(tool_calls=[RawToolCall("c1", "get_accounts", "{}")]),
        reply("**Net worth** is $0.00. An index fund is one way, and $5.55 is a guess."),
    ]
    client.force_login(ai_user)
    response = client.post(reverse("ai_chat"), {"message": "What's my net worth?"})
    conversation = Conversation.objects.get(user=ai_user)
    assert response.status_code == 302 and response.url == conversation.get_absolute_url()
    page = text(client.get(response.url))
    assert "What's my net worth?" in page
    assert "<strong>Net worth</strong> is $0.00." in page
    assert "Looked at: Accounts and net worth" in page
    assert "Check these in the app: 5.55" in page
    assert page.count(chat.INVESTMENT_NOTE) == 2  # the page's notice and the answer's


def test_an_htmx_post_answers_the_panel_and_pushes_the_new_url(client, ai_user, fake_llm):
    fake_llm.replies = [reply("You spent $0.00.")]
    client.force_login(ai_user)
    response = client.post(reverse("ai_chat"), {"message": "Dining?"}, **HTMX)
    conversation = Conversation.objects.get(user=ai_user)
    assert response["HX-Push-Url"] == conversation.get_absolute_url()
    body = text(response)
    assert body.lstrip().startswith('<div id="chat-panel"') and "<html" not in body
    assert f'hx-post="{conversation.get_absolute_url()}"' in body
    assert "You spent $0.00." in body

    again = client.post(conversation.get_absolute_url(), {"message": "Groceries?"}, **HTMX)
    assert "HX-Push-Url" not in again
    assert conversation.messages.count() == 4


def test_a_failed_question_keeps_the_text_and_saves_nothing(client, ai_user, fake_llm):
    client.force_login(ai_user)
    question = "Was card 4111 1111 1111 1111 charged?"
    for extra in ({}, HTMX):
        response = client.post(reverse("ai_chat"), {"message": question}, **extra)
        assert response.status_code == 200
        body = text(response)
        assert "Nothing was sent" in body and "card number" in body
        assert f">{question}</textarea>" in body
    assert not ChatMessage.objects.exists() and fake_llm.calls == []
    assert LLMCallLog.objects.filter(user=ai_user, status=CallStatus.BLOCKED).count() == 2


def test_an_empty_question_is_refused(client, ai_user, fake_llm):
    client.force_login(ai_user)
    response = client.post(reverse("ai_chat"), {"message": " "}, **HTMX)
    assert "Type a question first." in text(response)
    assert fake_llm.calls == []


def test_another_users_chat_is_a_404_and_reaches_no_ai(client, ai_user, bob, fake_llm):
    conversation = conversation_for(ai_user)
    client.force_login(bob)
    url = conversation.get_absolute_url()
    assert client.get(url).status_code == 404
    assert client.post(url, {"message": "Hi"}, **HTMX).status_code == 404
    assert fake_llm.calls == []
    assert conversation.messages.count() == 2


def test_the_list_shows_only_the_users_chats(client, ai_user, bob):
    mine = conversation_for(ai_user, question="Mine?")
    conversation_for(bob, question="Bob's secret?")
    client.force_login(ai_user)
    page = text(client.get(mine.get_absolute_url()))
    assert "Mine?" in page and "Bob's secret?" not in page
    assert 'aria-current="page">Mine?' in page


def test_the_chat_list_marks_the_current_chat_and_offers_a_quiet_delete(client, ai_user):
    first = conversation_for(ai_user, question="First question?")
    second = conversation_for(ai_user, question="Second question?")
    client.force_login(ai_user)
    page = text(client.get(second.get_absolute_url()))
    assert page.count('<li class="current">') == 1
    assert f'<a class="chat-title" href="{second.get_absolute_url()}" aria-current="page">' in page
    assert f'<a class="chat-title" href="{first.get_absolute_url()}">First question?</a>' in page
    for conversation in (first, second):
        delete = reverse("ai_chat_delete", kwargs={"pk": conversation.pk})
        assert f'<a href="{delete}" aria-label="Delete the chat {conversation.title}">' in page
    assert page.count('<span class="chat-meta">') == 2 and "<time datetime=" in page
    # an open chat offers a new one; the new-chat page marks none
    assert f'<a class="button primary" href="{reverse("ai_chat")}">New chat</a>' in page
    assert '<li class="current">' not in text(client.get(reverse("ai_chat")))


def test_delete_confirms_then_deletes(client, ai_user):
    conversation = conversation_for(ai_user)
    client.force_login(ai_user)
    url = reverse("ai_chat_delete", kwargs={"pk": conversation.pk})
    assert "Delete this chat?" in text(client.get(url))
    response = client.post(url)
    assert response.status_code == 302 and response.url == reverse("ai_chat")
    assert not Conversation.objects.exists() and not ChatMessage.objects.exists()


def test_the_activity_page_filters_chat_requests(client, alice):
    for task in ("chat", "categorize"):
        LLMCallLog.objects.create(
            user=alice, provider="groq", model="openai/gpt-oss-120b", task=task, status="ok"
        )
    client.force_login(alice)
    everything = text(client.get(reverse("ai_activity")))
    assert "Chat answers" in everything and "Category suggestions" in everything
    only_chat = text(client.get(reverse("ai_activity") + "?task=chat"))
    assert "Chat answers" in only_chat and "Category suggestions" not in only_chat
    assert '<strong aria-current="page">Chat</strong>' in only_chat
    unknown = text(client.get(reverse("ai_activity") + "?task=nope"))
    assert "Category suggestions" in unknown


# --- Waiting on the provider's rate limit ---


def _tight(answer, reset="600s"):
    """A reply after which the minute's 8,000 tokens are used up until `reset`."""
    from dataclasses import replace

    from apps.ai import ratelimits

    limits = ratelimits.parse_headers(
        {
            "x-ratelimit-limit-tokens": "8000",
            "x-ratelimit-remaining-tokens": "0",
            "x-ratelimit-reset-tokens": reset,
        }
    )
    return replace(answer, limits=limits)


def _waiting_turn(client, user, fake_llm, **extra):
    fake_llm.replies = [
        _tight(reply(tool_calls=[RawToolCall("c1", "get_accounts", "{}")])),
        reply("Your net worth is $0.00."),
    ]
    client.force_login(user)
    return client.post(reverse("ai_chat"), {"message": "What's my net worth?"}, **extra)


def test_a_turn_that_has_to_wait_shows_why_and_resumes_by_itself(client, ai_user, fake_llm):
    from django.core.cache import cache

    from apps.ai.models import PendingTurn

    response = _waiting_turn(client, ai_user, fake_llm, **HTMX)
    page = text(response)
    pending = PendingTurn.objects.get(user=ai_user)
    assert "HX-Push-Url" not in response  # no chat yet: only answered turns are saved
    assert not Conversation.objects.exists()
    assert "What's my net worth?" in page  # the question stays on the page
    assert "Waiting for the AI provider's rate limit" in page
    assert "Your Groq plan allows 8,000 tokens a minute" in page
    assert 'aria-live="polite"' in page and 'x-data="chatWait"' in page
    assert f'data-url="{reverse("ai_chat_wait", kwargs={"turn": pending.pk})}"' in page
    turn_url = reverse("ai_chat_turn", kwargs={"pk": pending.pk})
    assert f'hx-post="{turn_url}" hx-trigger="load delay:' in page
    assert "Try now" in page and "Cancel question" in page
    assert "Your question is kept and carries on by itself at " in page and ".." not in page
    assert 'id="chat-form"' not in page  # one question at a time
    # Reloading the new-chat page shows it still waiting.
    assert "Waiting for the AI provider's rate limit" in text(client.get(reverse("ai_chat")))

    cache.clear()  # the limit has refilled
    response = client.post(turn_url, **HTMX)
    conversation = Conversation.objects.get(user=ai_user)
    assert response["HX-Push-Url"] == conversation.get_absolute_url()
    page = text(response)
    assert "Your net worth is $0.00." in page and 'id="chat-form"' in page
    # The notice is back to hidden, ready for a wait in the next question's request.
    assert "Your Groq plan allows" not in page and "Try now" not in page
    assert 'class="chat-wait-box" x-bind:hidden="idle" hidden' in page
    assert not PendingTurn.objects.exists() and len(fake_llm.calls) == 2


def test_a_plain_post_that_waits_redirects_to_the_waiting_chat(client, ai_user, fake_llm):
    response = _waiting_turn(client, ai_user, fake_llm)
    assert response.status_code == 302 and response.url == reverse("ai_chat")
    page = text(client.get(response.url))
    assert "Your Groq plan allows" in page and "Try now" in page


def test_cancel_puts_the_question_back(client, ai_user, fake_llm):
    from apps.ai.models import PendingTurn

    _waiting_turn(client, ai_user, fake_llm, **HTMX)
    pending = PendingTurn.objects.get()
    url = reverse("ai_chat_turn", kwargs={"pk": pending.pk})
    page = text(client.post(url, {"action": "cancel"}, **HTMX))
    assert not PendingTurn.objects.exists()
    assert ">What's my net worth?</textarea>" in page
    assert len(fake_llm.calls) == 1


def test_a_resume_that_fails_shows_the_error_with_the_question(client, ai_user, fake_llm):
    from django.core.cache import cache

    from apps.ai.models import PendingTurn
    from apps.ai.providers import ProviderError

    _waiting_turn(client, ai_user, fake_llm, **HTMX)
    fake_llm.replies.append(ProviderError("http_500"))
    fake_llm.replies[1] = ProviderError("http_500")
    cache.clear()
    url = reverse("ai_chat_turn", kwargs={"pk": PendingTurn.objects.get().pk})
    page = text(client.post(url, **HTMX))
    assert "didn't answer" in page and ">What's my net worth?</textarea>" in page
    assert not PendingTurn.objects.exists() and not ChatMessage.objects.exists()


def test_another_user_cant_resume_or_cancel_a_waiting_turn(client, ai_user, bob, fake_llm):
    from apps.ai.models import PendingTurn

    _waiting_turn(client, ai_user, fake_llm, **HTMX)
    pending = PendingTurn.objects.get()
    url = reverse("ai_chat_turn", kwargs={"pk": pending.pk})
    client.force_login(bob)
    assert client.post(url, **HTMX).status_code == 404
    assert client.post(url, {"action": "cancel"}).status_code == 404
    assert PendingTurn.objects.filter(pk=pending.pk).exists() and len(fake_llm.calls) == 1
    # Bob's own chat page doesn't show it.
    assert "What's my net worth?" not in text(client.get(reverse("ai_chat")))


def test_the_page_can_ask_whether_its_request_is_waiting(client, ai_user, bob):
    import uuid

    key = str(uuid.uuid4())
    chat.wait_notifier(ai_user, key)(22.6, "Your Groq plan allows 8,000 tokens a minute.")
    client.force_login(ai_user)
    response = client.get(reverse("ai_chat_wait", kwargs={"turn": key}))
    data = response.json()
    assert response["Cache-Control"] == "no-store"
    assert data["waiting"] is True and data["reason"].startswith("Your Groq plan")
    assert 21 <= data["seconds"] <= 23 and data["words"].startswith("About 2")
    client.force_login(bob)
    assert client.get(reverse("ai_chat_wait", kwargs={"turn": key})).json() == {"waiting": False}


def test_a_question_sends_the_pages_wait_key(client, ai_user, fake_llm, monkeypatch):
    import uuid

    keys = []
    real = chat.wait_notifier
    monkeypatch.setattr(
        chat, "wait_notifier", lambda user, key: keys.append(key) or real(user, key)
    )
    client.force_login(ai_user)
    page = text(client.get(reverse("ai_chat")))
    assert 'name="turn" value="' in page and "js/chat.js" in page
    key = str(uuid.uuid4())
    client.post(reverse("ai_chat"), {"message": "Hi", "turn": key}, **HTMX)
    client.post(reverse("ai_chat"), {"message": "Hi", "turn": "not-a-uuid"}, **HTMX)
    assert keys[0] == key and uuid.UUID(keys[1])


# --- Questions one press away ---


def used(conversation, *labels):
    conversation.messages.filter(role="assistant").update(tools_used=list(labels))


def test_an_answer_offers_what_to_ask_next(client, ai_user):
    conversation = conversation_for(ai_user)
    client.force_login(ai_user)
    page = text(client.get(conversation.get_absolute_url()))
    assert "follow-ups" not in page  # it looked nothing up
    # Labels as `run_tool` saves them: the tool, then what it read.
    used(conversation, "Spending, December 2026", "Budgets, December 2026")
    page = text(client.get(conversation.get_absolute_url()))
    assert 'data-ask="How does that compare with last month?"' in page
    assert page.count('class="small ask-chip"') == 3
    scenario = {"label": "Scenario, 6 months", "url": "/planning/scenarios/"}
    used(conversation, "Subscriptions", scenario)
    page = text(client.get(conversation.get_absolute_url()))
    assert 'data-ask="How long would my savings last with that?"' in page
    assert page.count('class="small ask-chip"') == 1


def test_a_yearly_total_is_offered_only_for_one_merchant_or_category(client, ai_user):
    conversation = conversation_for(ai_user)
    client.force_login(ai_user)
    offered = 'data-ask="How much is that in total this year?"'
    for arguments, fits in (({}, False), ({"merchant": "Cafe"}, True)):
        _, label = chat.run_tool(ai_user, "find_transactions", arguments, date(2026, 12, 24))
        used(conversation, label)
        page = text(client.get(conversation.get_absolute_url()))
        assert (offered in page) is fits


def test_no_follow_ups_while_a_proposal_waits_or_with_ai_off(client, ai_user, fake_llm):
    client.force_login(ai_user)
    budget = '{"category": "Dining", "amount": "250", "period": "monthly"}'
    fake_llm.replies = [
        reply("", tool_calls=[RawToolCall("1", "get_accounts", "{}")]),
        reply("", tool_calls=[RawToolCall("2", "set_category_budget", budget)]),
        reply("I've drafted it; confirm it to set it."),
    ]
    client.post(reverse("ai_chat"), {"message": "Set my dining budget to $250 a month"})
    conversation = Conversation.objects.get()
    page = text(client.get(conversation.get_absolute_url()))
    assert "Confirm" in page and "follow-ups" not in page

    conversation.bundles.all().delete()
    url = conversation.get_absolute_url()
    assert "follow-ups" in text(client.get(url))
    AISettings.objects.filter(user=ai_user).update(enabled=False)
    assert "follow-ups" not in text(client.get(url))


@pytest.mark.parametrize(
    "name", ["budget_list", "trends", "recurring", "goal_list", "runway", "net_worth"]
)
def test_pages_offer_their_own_questions_with_ai_on(client, alice, name):
    from apps.ai import toolsets

    from .conftest import make_key, make_settings

    client.force_login(alice)
    assert "ask-about" not in text(client.get(reverse(name)))
    make_key(alice)
    make_settings(alice, enabled=True)
    response = client.get(reverse(name))
    page = text(response)
    questions = toolsets.PAGE_QUESTIONS[response.context["nav"]["page"]]
    assert questions
    for question in questions:
        assert f'data-ask="{question}"' in page
    # Without JS the link opens the Assistant page with the question typed in, from this page.
    assert f"&from={response.context['nav']['page']}" in page
