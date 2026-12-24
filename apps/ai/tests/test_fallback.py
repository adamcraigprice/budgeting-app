"""Provider fallback: a call refused for a daily limit goes once to the other free provider
(decisions.md, "Provider fallback on a daily limit")."""

from datetime import timedelta

import pytest
from django.test import override_settings
from django.utils import timezone

from apps.ai import gateway, providers, ratelimits, routing
from apps.ai.models import AISettings, AIUsage, CallStatus, LLMCallLog, LLMCredential
from apps.core.timebudget import TimeBudget

from .conftest import ANTHROPIC_KEY, CF_ACCOUNT, CF_TOKEN, make_key, make_settings, reply

pytestmark = pytest.mark.django_db

USER = [{"role": "user", "content": "How much did I spend on food?"}]
GROQ_CHAT = "groq:openai/gpt-oss-120b"
MINUTE = {
    "x-ratelimit-limit-tokens": "8000",
    "x-ratelimit-remaining-tokens": "0",
    "x-ratelimit-reset-tokens": "40s",
}


def daily_429(seconds=18000):
    headers = {"retry-after": str(seconds)}
    return providers.RateLimited(retry_after=seconds, limits=ratelimits.parse_headers(headers))


@pytest.fixture
def both(alice):
    """Alice with AI on, Groq the default, working Groq and Cloudflare keys, and the chat
    picked on Groq (without a pick the chat goes to Cloudflare first: FAST_FIRST)."""
    make_key(alice)
    make_key(alice, provider="cloudflare", api_key=CF_TOKEN, account_id=CF_ACCOUNT)
    make_settings(alice, enabled=True, task_models={"chat": GROQ_CHAT})
    return alice


@pytest.mark.parametrize(
    ("provider", "model", "expected"),
    [
        ("groq", "openai/gpt-oss-120b", ("cloudflare", "@cf/openai/gpt-oss-120b")),
        ("groq", "openai/gpt-oss-20b", ("cloudflare", "@cf/openai/gpt-oss-20b")),
        ("groq", "qwen/qwen3.8-27b", ("cloudflare", "@cf/openai/gpt-oss-120b")),
        ("cloudflare", "@cf/openai/gpt-oss-120b", ("groq", "openai/gpt-oss-120b")),
        (
            "cloudflare",
            "@cf/meta/llama-3.3-70b-instruct-fp8-fast",
            ("groq", "openai/gpt-oss-120b"),
        ),
        ("anthropic", "claude-opus-5-5", None),
    ],
)
def test_the_fallback_model_has_the_same_weights_or_is_the_best(provider, model, expected):
    connected = dict.fromkeys(("groq", "cloudflare", "anthropic"))
    assert routing.fallback(provider, model, connected) == expected


def test_the_fallback_needs_a_working_key_and_a_model_it_offers():
    assert routing.fallback("groq", "openai/gpt-oss-120b", {"groq": None}) is None
    offered = {"groq": None, "cloudflare": ["@cf/openai/gpt-oss-20b"]}
    assert routing.fallback("groq", "openai/gpt-oss-120b", offered) == (
        "cloudflare",
        "@cf/openai/gpt-oss-20b",
    )


def test_a_daily_429_retries_on_cloudflare_with_the_same_model(both, fake_llm):
    fake_llm.replies = [daily_429(), reply("from cloudflare")]
    result = gateway.call(both, "chat", USER, deadline=TimeBudget(200))
    assert [(c[0], c[3].model) for c in fake_llm.calls] == [
        ("groq", "openai/gpt-oss-120b"),
        ("cloudflare", "@cf/openai/gpt-oss-120b"),
    ]
    assert fake_llm.calls[1][1:3] == (CF_TOKEN, CF_ACCOUNT)
    # Cloudflare gets the chat's own cap (Groq's 2,000 is a Groq rule).
    assert fake_llm.calls[1][3].max_tokens == 4000
    assert (result.text, result.provider, result.fallback_from) == (
        "from cloudflare",
        "cloudflare",
        "groq",
    )
    rows = list(
        LLMCallLog.objects.order_by("created_at").values_list("provider", "status", "fallback_from")
    )
    assert rows == [("groq", CallStatus.RATE_LIMITED, ""), ("cloudflare", CallStatus.OK, "groq")]


def test_later_calls_go_straight_to_cloudflare_until_groq_resets(both, fake_llm):
    fake_llm.replies = [daily_429(), reply("one"), reply("two")]
    gateway.call(both, "chat", USER, deadline=TimeBudget(200))
    result = gateway.call(both, "chat", USER, deadline=TimeBudget(200))
    assert [c[0] for c in fake_llm.calls] == ["groq", "cloudflare", "cloudflare"]
    assert result.fallback_from == "groq"
    # The paced Groq call isn't logged: Cloudflare's row says why it answered.
    assert LLMCallLog.objects.filter(provider="groq").count() == 1


def test_a_minute_limit_still_waits_instead(both, fake_llm):
    fake_llm.replies = [
        providers.RateLimited(retry_after=40, limits=ratelimits.parse_headers(MINUTE))
    ]
    with pytest.raises(gateway.RateLimited) as caught:
        gateway.call(both, "chat", USER, deadline=TimeBudget(200))
    assert [c[0] for c in fake_llm.calls] == ["groq"]
    assert caught.value.provider_label == "Groq"


def test_an_unknown_reset_isnt_counted_as_daily(both, fake_llm):
    fake_llm.replies = [providers.RateLimited()]
    with pytest.raises(gateway.RateLimited):
        gateway.call(both, "categorize", USER, deadline=TimeBudget(60))
    assert {c[0] for c in fake_llm.calls} == {"groq"}


def test_no_cloudflare_key_means_no_fallback(alice, fake_llm):
    make_key(alice)
    make_key(alice, provider="anthropic", api_key=ANTHROPIC_KEY)
    make_settings(alice, enabled=True)
    fake_llm.replies = [daily_429()]
    with pytest.raises(gateway.RateLimited) as caught:
        gateway.call(alice, "chat", USER, deadline=TimeBudget(200))
    assert [c[0] for c in fake_llm.calls] == ["groq"]  # never Anthropic
    assert gateway.is_daily(caught.value)
    # Without a fallback the paced call is logged, as before.
    with pytest.raises(gateway.RateLimited):
        gateway.call(alice, "chat", USER, deadline=TimeBudget(200))
    assert LLMCallLog.objects.filter(error="paced").count() == 1


def test_cloudflare_falls_back_to_groq(alice, fake_llm):
    make_key(alice)
    make_key(alice, provider="cloudflare", api_key=CF_TOKEN, account_id=CF_ACCOUNT)
    make_settings(alice, enabled=True, provider="cloudflare")
    fake_llm.replies = [daily_429(), reply("from groq")]
    result = gateway.call(alice, "categorize", USER, deadline=TimeBudget(60))
    assert [(c[0], c[3].model) for c in fake_llm.calls][1] == ("groq", "openai/gpt-oss-120b")
    assert result.fallback_from == "cloudflare"


def test_anthropic_never_falls_back(alice, fake_llm):
    make_key(alice, provider="anthropic", api_key=ANTHROPIC_KEY)
    make_key(alice)
    make_settings(alice, enabled=True, provider="anthropic")
    fake_llm.replies = [
        providers.RateLimited(
            retry_after=None,
            limits=ratelimits.parse_headers(
                {
                    "anthropic-ratelimit-requests-limit": "50",
                    "anthropic-ratelimit-requests-remaining": "0",
                    "anthropic-ratelimit-requests-reset": (
                        timezone.now() + timedelta(hours=3)
                    ).isoformat(),
                }
            ),
        )
    ]
    with pytest.raises(gateway.RateLimited):
        gateway.call(alice, "chat", USER, deadline=TimeBudget(200))
    assert {c[0] for c in fake_llm.calls} == {"anthropic"}


def test_both_used_up_names_the_one_that_frees_up_first(both, fake_llm):
    fake_llm.replies = [daily_429(), daily_429(3600)]
    with pytest.raises(gateway.RateLimited) as caught:
        gateway.call(both, "chat", USER, deadline=TimeBudget(200))
    assert caught.value.provider_label == "Cloudflare Workers AI"
    assert caught.value.resets_at < timezone.now() + timedelta(hours=2)


def test_both_used_up_with_no_cloudflare_reset_names_groqs(both, fake_llm):
    fake_llm.replies = [daily_429(), providers.RateLimited()]
    with pytest.raises(gateway.RateLimited) as caught:
        gateway.call(both, "chat", USER, deadline=TimeBudget(200))
    assert caught.value.provider_label == "Groq"


def test_the_fallback_checks_the_monthly_cap_with_its_own_limit(both, fake_llm):
    # 4,000 tokens on Cloudflare would cross a cap that Groq's 2,000 fits under.
    settings = AISettings.objects.get(user=both)
    settings.monthly_token_cap = 10_000
    settings.save()
    AIUsage.objects.create(user=both, month=timezone.localdate().replace(day=1), tokens_in=7_000)
    fake_llm.replies = [daily_429()]
    with pytest.raises(gateway.OverCap):
        gateway.call(both, "chat", USER, deadline=TimeBudget(200))
    assert [c[0] for c in fake_llm.calls] == ["groq"]
    assert LLMCallLog.objects.filter(provider="cloudflare", status=CallStatus.OVER_CAP).exists()


def test_a_refused_cloudflare_key_is_marked_and_named(both, fake_llm):
    fake_llm.replies = [daily_429(), providers.KeyRejected()]
    with pytest.raises(gateway.KeyRejected) as caught:
        gateway.call(both, "chat", USER, deadline=TimeBudget(200))
    assert "Cloudflare Workers AI refused your key" in caught.value.message
    assert LLMCredential.objects.get(user=both, provider="cloudflare").status == "invalid"


def test_another_users_cloudflare_key_is_never_used(alice, bob, fake_llm):
    make_key(alice)
    make_settings(alice, enabled=True)
    make_key(bob, provider="cloudflare", api_key=CF_TOKEN, account_id=CF_ACCOUNT)
    fake_llm.replies = [daily_429()]
    with pytest.raises(gateway.RateLimited):
        gateway.call(alice, "chat", USER, deadline=TimeBudget(200))
    assert [c[0] for c in fake_llm.calls] == ["groq"]


@override_settings(DEBUG=True)
def test_the_eval_override_never_falls_back(both, fake_llm):
    fake_llm.replies = [daily_429()]
    with gateway.model_override("groq", "openai/gpt-oss-120b"):
        with pytest.raises(gateway.RateLimited):
            gateway.call(both, "chat", USER, deadline=TimeBudget(200))
    assert [c[0] for c in fake_llm.calls] == ["groq"]


def test_tool_turns_carry_over_to_the_fallback(both, fake_llm):
    from apps.ai.providers import RawToolCall

    tool = {
        "name": "get_spending",
        "description": "Spending",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
    }
    fake_llm.replies = [reply(tool_calls=[RawToolCall("call_1", "get_spending", "{}")])]
    first = gateway.call(both, "chat", USER, tools=[tool], deadline=TimeBudget(200))
    messages = [
        *USER,
        gateway.assistant_message(first),
        gateway.tool_message(first.tool_calls[0], '{"total": "120.00"}'),
    ]
    fake_llm.replies = [daily_429(), reply("You spent $120.00.")]
    fake_llm.calls.clear()
    result = gateway.call(both, "chat", messages, tools=[tool], deadline=TimeBudget(200))
    assert result.provider == "cloudflare" and result.text == "You spent $120.00."
    assert fake_llm.calls[1][3].messages == messages


# --- What the pages say ---


def page(client, user, name):
    import html

    from django.urls import reverse

    client.force_login(user)
    return html.unescape(client.get(reverse(name)).content.decode())


def fallback_log(user, created_at=None, **fields):
    row = LLMCallLog.objects.create(
        user=user,
        provider="cloudflare",
        model="@cf/openai/gpt-oss-120b",
        task="chat",
        status=CallStatus.OK,
        fallback_from="groq",
        **fields,
    )
    if created_at is not None:
        LLMCallLog.objects.filter(pk=row.pk).update(created_at=created_at)
    return row


def test_settings_say_cloudflare_carries_on(client, both):
    text = page(client, both, "ai_settings")
    assert "When Groq's daily limit runs out, the AI carries on with your Cloudflare" in text
    assert "Fallback" not in text


def test_settings_offer_the_key_that_would_carry_on(client, ai_user):
    text = page(client, ai_user, "ai_settings")
    assert "Add a Cloudflare Workers AI key (also free) and the AI carries on" in text


def test_settings_say_nothing_for_anthropic(client, alice):
    make_key(alice, provider="anthropic", api_key=ANTHROPIC_KEY)
    make_settings(alice, enabled=True, provider="anthropic")
    assert "daily limit runs out" not in page(client, alice, "ai_settings")


def test_settings_name_who_answered_today(client, both, bob):
    fallback_log(bob)  # another user's fallback never shows
    assert "Fallback" not in page(client, both, "ai_settings")
    fallback_log(both)
    text = page(client, both, "ai_settings")
    assert "Cloudflare Workers AI answered at" in text
    assert "because Groq's daily limit ran out" in text


def test_settings_drop_the_note_once_groq_answers_again(client, both):
    fallback_log(both, created_at=timezone.now() - timedelta(minutes=5))
    LLMCallLog.objects.create(
        user=both, provider="groq", model="openai/gpt-oss-120b", task="chat", status="ok"
    )
    assert "Fallback" not in page(client, both, "ai_settings")


def test_settings_forget_yesterdays_fallback(client, both):
    fallback_log(both, created_at=timezone.now() - timedelta(days=2))
    assert "Fallback" not in page(client, both, "ai_settings")


def test_activity_names_the_fallback(client, both):
    fallback_log(both)
    text = page(client, both, "ai_activity")
    assert "(Cloudflare Workers AI, Groq's daily limit ran out)" in text


# --- Chat goes to Cloudflare first ---


@pytest.fixture
def fast(alice):
    """Alice with AI on, Groq the default, working Groq and Cloudflare keys and no picks."""
    make_key(alice)
    make_key(alice, provider="cloudflare", api_key=CF_TOKEN, account_id=CF_ACCOUNT)
    make_settings(alice, enabled=True)
    return alice


def test_chat_and_proposals_go_to_cloudflare_first(fast, fake_llm):
    for task in ("chat", "proposals"):
        result = gateway.call(fast, task, USER, deadline=TimeBudget(200))
        assert (result.provider, result.model) == ("cloudflare", "@cf/openai/gpt-oss-120b")
        assert result.fallback_from == ""
    assert gateway.route(fast, "chat") == ("cloudflare", "@cf/openai/gpt-oss-120b")


@pytest.mark.parametrize("task", ["categorize", "merchant_names", "summaries", "scenarios"])
def test_background_tasks_stay_on_groq(fast, fake_llm, task):
    assert gateway.call(fast, task, USER, deadline=TimeBudget(200)).provider == "groq"


def test_a_pick_for_the_chat_wins(fast, fake_llm):
    AISettings.objects.filter(user=fast).update(task_models={"chat": GROQ_CHAT})
    assert gateway.call(fast, "chat", USER).provider == "groq"


def test_without_a_cloudflare_key_the_chat_stays_on_groq(ai_user, fake_llm):
    assert gateway.call(ai_user, "chat", USER).provider == "groq"


def test_an_invalid_cloudflare_key_isnt_used(alice, fake_llm):
    make_key(alice)
    make_key(
        alice, provider="cloudflare", api_key=CF_TOKEN, account_id=CF_ACCOUNT, status="invalid"
    )
    make_settings(alice, enabled=True)
    assert gateway.call(alice, "chat", USER).provider == "groq"


def test_anthropic_default_users_keep_anthropic(alice, fake_llm):
    make_key(alice, provider="anthropic", api_key=ANTHROPIC_KEY)
    make_key(alice, provider="cloudflare", api_key=CF_TOKEN, account_id=CF_ACCOUNT)
    make_settings(alice, enabled=True, provider="anthropic")
    assert gateway.call(alice, "chat", USER).provider == "anthropic"


def test_cloudflares_used_up_day_sends_the_chat_to_groq(fast, fake_llm):
    fake_llm.replies = [daily_429(), reply("from groq"), reply("groq again")]
    result = gateway.call(fast, "chat", USER, deadline=TimeBudget(200))
    assert (result.provider, result.fallback_from) == ("groq", "cloudflare")
    # Groq gets the chat's lower cap.
    assert fake_llm.calls[1][3].max_tokens == 1200
    gateway.call(fast, "chat", USER, deadline=TimeBudget(200))
    assert [c[0] for c in fake_llm.calls] == ["cloudflare", "groq", "groq"]


def test_settings_show_the_chat_on_cloudflare(client, fast):
    text = page(client, fast, "ai_settings")
    assert "Answers come from <strong>GPT-OSS 120B</strong> with your Cloudflare" in text
    assert "Runs chat answers with GPT-OSS 120B." in text
    assert "category suggestions, tidier merchant names and check-ins" in text
