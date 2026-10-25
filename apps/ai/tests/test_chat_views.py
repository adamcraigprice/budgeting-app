"""The chat pages: a new chat, a conversation (htmx and plain posts), delete, the nav item, and
the AI activity page's chat filter. The model is `fake_llm`."""

import html

import pytest
from django.urls import reverse

from apps.ai import chat
from apps.ai.models import CallStatus, ChatMessage, Conversation, LLMCallLog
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


def test_ai_off_points_to_settings(client, alice):
    client.force_login(alice)
    page = text(client.get(reverse("ai_chat")))
    assert "AI is off" in page and reverse("ai_settings") in page
    assert 'id="chat-form"' not in page
    assert chat.INVESTMENT_NOTE in page


def test_new_chat_page(client, ai_user):
    client.force_login(ai_user)
    page = text(client.get(reverse("ai_chat")))
    assert 'id="chat-form"' in page and "How much did I spend on dining this month?" in page
    assert (
        "Education only, not financial advice." in page
        and "Nothing changes until you do, and it can never delete anything or move money" in page
    )
    assert "kept, encrypted, until you delete them" in page
    assert 'href="/ai/chat/"' in page and "Ask AI" in page  # the sidebar item


def test_a_plain_post_starts_a_chat_and_redirects(client, ai_user, fake_llm):
    fake_llm.replies = [
        reply(tool_calls=[RawToolCall("c1", "get_accounts", "{}")]),
        reply("**Net worth** is $0.00. A TFSA is an account type, and $5.55 is a guess."),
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
