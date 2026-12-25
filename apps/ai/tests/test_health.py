"""What stops the AI answering (a refused key, the month's limit) is said with the button that
fixes it: under the question that failed, and before the next one is typed."""

import html

import pytest
from django.urls import reverse

from apps.ai import gateway, health, providers
from apps.ai.models import AISettings, AIUsage, ChatMessage, Conversation, LLMCredential

from .conftest import make_key

pytestmark = pytest.mark.django_db

HTMX = {"HX-Request": "true"}
OPENCODE_KEY = "sk-" + "o" * 44 + "c0de"
REFUSED = "Groq refused your key, so the AI can't answer until you replace it."


def text(response):
    return html.unescape(response.content.decode())


def use(user, tokens, cap=1_000_000):
    AISettings.objects.filter(user=user).update(monthly_token_cap=cap)
    AIUsage.objects.update_or_create(
        user=user, month=gateway._month_start(), defaults={"tokens_in": tokens, "tokens_out": 0}
    )


def test_a_refused_key_comes_with_its_button_everywhere_you_can_ask(client, ai_user, fake_llm):
    fake_llm.replies = [providers.KeyRejected("key_rejected")]
    client.force_login(ai_user)
    key = LLMCredential.objects.get(user=ai_user)
    button = f'href="{reverse("ai_key_replace", args=[key.pk])}">Replace the key</a>'
    for _ in range(2):  # the second one isn't sent: the key is known not to work
        page = text(
            client.post(reverse("ai_panel"), {"message": "How much did I spend?"}, headers=HTMX)
        )
        assert page.count(REFUSED) == 1 and button in page
        assert "How much did I spend?</textarea>" in page
    for url in ("home", "ai_chat", "ai_panel"):
        page = text(client.get(reverse(url), headers=HTMX if url == "ai_panel" else {}))
        assert page.count(REFUSED) == 1 and button in page, url
        assert "data-starter" not in page and "Try one of these" not in page, url
    key.status = "connected"
    key.save()
    assert REFUSED not in text(client.get(reverse("home")))


def test_the_limit_is_said_at_80_percent_and_when_it_is_reached(client, ai_user, fake_llm):
    client.force_login(ai_user)
    use(ai_user, 799_000)
    assert health.trouble(ai_user) is None
    use(ai_user, 850_000)
    page = text(client.get(reverse("ai_panel"), headers=HTMX))
    assert "You've used 85% of this month's AI limit: room for about 12 more questions." in page
    assert "data-starter" in page  # it can still answer
    use(ai_user, 999_900)
    page = text(
        client.post(reverse("ai_panel"), {"message": "How much did I spend?"}, headers=HTMX)
    )
    assert fake_llm.calls == []
    said = f"This month's AI limit is used up. It starts over on {health._resets()}."
    button = f'href="{reverse("ai_activity")}">Raise the limit</a>'
    assert said in page and button in page
    for url in ("home", "ai_settings", "ai_chat"):
        page = text(client.get(reverse(url), headers=HTMX if url == "ai_panel" else {}))
        assert said in page and button in page, url


def test_a_small_limit_says_when_another_question_wont_fit(client, ai_user, fake_llm):
    """77% of 20,000 is under the usual warning, and still too little to ask with (ISSUE-905)."""
    client.force_login(ai_user)
    make_key(ai_user, provider="opencode_go", api_key=OPENCODE_KEY)
    AISettings.objects.filter(user=ai_user).update(provider="opencode_go")
    use(ai_user, 0, cap=20_000)
    assert health.trouble(ai_user) is None
    use(ai_user, 15_500, cap=20_000)
    said = (
        "This month's AI limit has 4,500 tokens left, and a question needs about 18,000. It starts "
        f"over on {health._resets()}."
    )
    for url in ("home", "ai_chat"):
        page = text(client.get(reverse(url)))
        assert said in page and ">Raise the limit</a>" in page, url
        assert "data-starter" not in page, url
    page = text(
        client.post(reverse("ai_panel"), {"message": "How much did I spend?"}, headers=HTMX)
    )
    assert fake_llm.calls == [] and page.count(said) == 1  # it was so: the question is refused
    assert "15,500 of 20,000 tokens used, not enough for a question" in text(
        client.get(reverse("ai_activity"))
    )


def test_a_question_needs_room_for_its_answer_too(ai_user):
    """The gateway sets the longest answer aside before it asks."""
    use(ai_user, 987_500)  # 12,500 left: a question's usual 12,000, but not with an answer
    assert health.trouble(ai_user).stops
    use(ai_user, 980_000)
    assert not health.trouble(ai_user).stops


def test_the_limit_is_also_counted_in_the_users_own_questions(client, ai_user):
    client.force_login(ai_user)
    use(ai_user, 400_000)
    page = text(client.get(reverse("ai_activity")))
    assert "400,000 of 1,000,000 tokens used, room for about 50 more questions." in page
    assert "A question takes about 12,000 tokens, so the limit is about 83 questions" in page
    chat = Conversation.objects.create(user=ai_user, title="A chat")
    for tokens in (19_000, 21_000):
        ChatMessage.objects.create(
            user=ai_user, conversation=chat, role="assistant", content="ok", tokens_in=tokens
        )
    page = text(client.get(reverse("ai_activity")))
    assert "room for about 30 more questions" in page and "about 50 questions a month" in page
