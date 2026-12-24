import json
import logging

import pytest

from apps.ai import gateway, providers, routing
from apps.ai.models import AISettings, AIUsage, CallStatus, CredentialStatus, LLMCallLog
from apps.ai.providers import RawToolCall
from apps.core.timebudget import TimeBudget

from .conftest import ANTHROPIC_KEY, CF_ACCOUNT, CF_TOKEN, GROQ_KEY, make_key, make_settings, reply

pytestmark = pytest.mark.django_db

USER = [{"role": "user", "content": "2026-10-20, Pizza Nova, -24.50"}]
TOOL = {
    "name": "set_budget",
    "description": "Propose a budget",
    "parameters": {
        "type": "object",
        "properties": {"category": {"type": "string"}, "amount": {"type": "string"}},
        "required": ["category", "amount"],
    },
}


def test_sends_with_the_users_own_key_and_its_best_model(ai_user, fake_llm):
    result = gateway.call(ai_user, "categorize", USER)
    provider, api_key, account_id, request = fake_llm.calls[0]
    assert (provider, api_key, account_id) == ("groq", GROQ_KEY, "")
    assert request.model == "openai/gpt-oss-120b"
    assert request.messages == USER
    assert request.max_tokens == routing.TASKS_BY_KEY["categorize"].cap_for("groq")
    assert (result.text, result.provider, result.model) == ("ok", "groq", "openai/gpt-oss-120b")
    assert (result.tokens_in, result.tokens_out) == (10, 5)


def test_a_key_without_the_top_model_uses_the_best_it_has(alice, fake_llm):
    make_key(alice, offered_models=["qwen/qwen3.8-27b", "openai/gpt-oss-20b"])
    make_settings(alice, enabled=True)
    gateway.call(alice, "chat", USER)
    assert fake_llm.calls[0][3].model == "qwen/qwen3.8-27b"


def test_a_user_pick_wins(alice, fake_llm):
    make_key(alice)
    make_key(alice, provider="anthropic", api_key=ANTHROPIC_KEY)
    make_settings(alice, enabled=True, task_models={"chat": "anthropic:claude-sonnet-5-5"})
    gateway.call(alice, "chat", USER)
    provider, api_key, _, request = fake_llm.calls[0]
    assert (provider, api_key, request.model) == ("anthropic", ANTHROPIC_KEY, "claude-sonnet-5-5")


def test_cloudflare_gets_its_account_id(alice, fake_llm):
    make_key(alice, provider="cloudflare", api_key=CF_TOKEN, account_id=CF_ACCOUNT)
    make_settings(alice, enabled=True, provider="cloudflare")
    gateway.call(alice, "categorize", USER)
    provider, api_key, account_id, request = fake_llm.calls[0]
    assert (provider, api_key, account_id) == ("cloudflare", CF_TOKEN, CF_ACCOUNT)
    assert request.model == "@cf/openai/gpt-oss-120b"


def test_a_pick_whose_key_is_gone_falls_back_to_the_default_provider(alice, fake_llm):
    make_key(alice)
    make_key(alice, provider="anthropic", api_key=ANTHROPIC_KEY, status=CredentialStatus.INVALID)
    make_settings(alice, enabled=True, task_models={"chat": "anthropic:claude-sonnet-5-5"})
    gateway.call(alice, "chat", USER)
    assert fake_llm.calls[0][:2] == ("groq", GROQ_KEY)


def test_ai_off_sends_nothing(alice, fake_llm):
    make_key(alice)
    with pytest.raises(gateway.AIOff):
        gateway.call(alice, "chat", USER)
    make_settings(alice, enabled=False)
    with pytest.raises(gateway.AIOff):
        gateway.call(alice, "chat", USER)
    assert fake_llm.calls == []
    assert not LLMCallLog.objects.exists()


def test_no_working_key_sends_nothing(alice, fake_llm):
    make_key(alice, status=CredentialStatus.INVALID)
    make_settings(alice, enabled=True)
    with pytest.raises(gateway.NoKey):
        gateway.call(alice, "chat", USER)
    assert fake_llm.calls == []


def test_another_users_key_is_never_used(alice, bob, fake_llm):
    make_key(bob)
    make_settings(alice, enabled=True)
    with pytest.raises(gateway.NoKey):
        gateway.call(alice, "chat", USER)


@pytest.mark.parametrize(
    "text, kind",
    [
        ("card 4111 1111 1111 1111", "card_number"),
        ("email me at someone@example.com", "email"),
        ("my account 123456789012", "long_digit_string"),
        ("call 416-555-0199", "phone"),
        ("key gsk_" + "a" * 48, "api_key"),
    ],
)
def test_the_scanner_blocks_and_logs_the_pattern_type_only(ai_user, fake_llm, caplog, text, kind):
    messages = [{"role": "user", "content": text}]
    with caplog.at_level(logging.WARNING, logger="apps.ai.gateway"):
        with pytest.raises(gateway.Blocked) as caught:
            gateway.call(ai_user, "chat", messages)
    assert fake_llm.calls == []
    log = LLMCallLog.objects.get()
    assert (log.status, log.blocked_kind_list) == (CallStatus.BLOCKED, [kind])
    assert (log.payload, log.response) == ("", "")
    assert text not in caplog.text and kind in caplog.text
    assert text not in caught.value.message
    assert not AIUsage.objects.exists()


def test_the_scanner_also_checks_the_system_prompt_and_tools(ai_user, fake_llm):
    messages = [{"role": "system", "content": "Transit 12345-001"}, *USER]
    with pytest.raises(gateway.Blocked):
        gateway.call(ai_user, "chat", messages)
    tool = {**TOOL, "description": "Reach me at 416-555-0199"}
    with pytest.raises(gateway.Blocked):
        gateway.call(ai_user, "chat", USER, tools=[tool])
    assert fake_llm.calls == []


def test_max_tokens_never_goes_above_the_tasks_cap(ai_user, fake_llm):
    cap = routing.TASKS_BY_KEY["categorize"].cap_for("groq")
    gateway.call(ai_user, "categorize", USER, max_tokens=cap * 10)
    gateway.call(ai_user, "categorize", USER, max_tokens=100)
    assert [call[3].max_tokens for call in fake_llm.calls] == [cap, 100]


def test_the_chat_asks_groq_for_1200_tokens_and_gives_thinking_models_room(alice, fake_llm):
    """Groq charges a call its whole max_tokens against the minute up front, so the chat asks
    it for 1,200; the other providers keep the task's 4,000."""
    make_key(alice)
    make_key(alice, "anthropic", api_key=ANTHROPIC_KEY)
    settings = make_settings(alice, enabled=True)
    gateway.call(alice, "chat", USER)
    gateway.call(alice, "chat", USER, max_tokens=10**6)
    settings.provider = "anthropic"
    settings.save()
    gateway.call(alice, "chat", USER)
    sent = [(call[0], call[3].max_tokens) for call in fake_llm.calls]
    assert sent == [("groq", 1200), ("groq", 1200), ("anthropic", 6000)]


def test_the_monthly_cap_stops_calls_before_sending(ai_user, fake_llm):
    settings = AISettings.objects.get(user=ai_user)
    settings.monthly_token_cap = routing.MIN_MONTHLY_TOKEN_CAP
    settings.save()
    AIUsage.objects.create(
        user=ai_user, month=gateway._month_start(), tokens_in=routing.MIN_MONTHLY_TOKEN_CAP - 1000
    )
    with pytest.raises(gateway.OverCap):
        gateway.call(ai_user, "chat", USER)
    assert fake_llm.calls == []
    assert LLMCallLog.objects.get().status == CallStatus.OVER_CAP
    # A small task still fits under what's left.
    gateway.call(ai_user, "categorize", USER, max_tokens=500)
    assert len(fake_llm.calls) == 1


def test_usage_adds_up_per_month(ai_user, fake_llm):
    fake_llm.replies = [reply("a", tokens_in=100, tokens_out=40)]
    gateway.call(ai_user, "chat", USER)
    gateway.call(ai_user, "chat", USER)
    usage = AIUsage.objects.get(user=ai_user)
    assert (usage.tokens_in, usage.tokens_out, usage.requests) == (200, 80, 2)
    assert gateway.tokens_this_month(ai_user) == 280


def test_the_call_log_holds_a_redacted_copy(ai_user, fake_llm):
    fake_llm.replies = [reply("Your card 4111 1111 1111 1111 is fine", tokens_in=7, tokens_out=3)]
    result = gateway.call(ai_user, "chat", USER)
    log = LLMCallLog.objects.get(pk=result.log_id)
    assert log.status == CallStatus.OK
    assert json.loads(log.payload)["messages"] == USER
    assert "4111" not in log.response and "[REDACTED:card_number]" in log.response
    assert (log.tokens_in, log.tokens_out, log.model, log.task) == (
        7,
        3,
        "openai/gpt-oss-120b",
        "chat",
    )
    # Stored encrypted: the raw column isn't the text.
    from django.db import connection

    with connection.cursor() as cursor:
        cursor.execute("SELECT payload FROM ai_llmcalllog WHERE id = %s", [log.pk.hex])
        assert "Pizza Nova" not in cursor.fetchone()[0]


def test_429_backs_off_and_retries(ai_user, fake_llm):
    fake_llm.replies = [providers.RateLimited(retry_after=3), providers.RateLimited(), reply("ok")]
    result = gateway.call(ai_user, "chat", USER, deadline=TimeBudget(240))
    assert result.text == "ok"
    assert len(fake_llm.calls) == 3
    assert fake_llm.sleeps == [3, 2]


def test_429_gives_up_after_the_retries(ai_user, fake_llm):
    fake_llm.replies = [providers.RateLimited()]
    with pytest.raises(gateway.RateLimited) as caught:
        gateway.call(ai_user, "chat", USER)
    assert len(fake_llm.calls) == gateway.MAX_RETRIES + 1
    assert "rate limit is used up" in caught.value.message
    log = LLMCallLog.objects.get()
    assert log.status == CallStatus.RATE_LIMITED
    assert AIUsage.objects.get(user=ai_user).requests == 1


def test_429_with_a_long_retry_after_doesnt_wait(ai_user, fake_llm):
    fake_llm.replies = [providers.RateLimited(retry_after=3600)]
    with pytest.raises(gateway.RateLimited):
        gateway.call(ai_user, "chat", USER)
    assert (len(fake_llm.calls), fake_llm.sleeps) == (1, [])


def test_429_never_waits_past_the_time_budget(ai_user, fake_llm):
    fake_llm.replies = [providers.RateLimited(retry_after=4)]
    clock = iter([0, 238, 238, 238]).__next__
    with pytest.raises(gateway.RateLimited):
        gateway.call(ai_user, "chat", USER, deadline=TimeBudget(240, clock=clock))
    assert fake_llm.sleeps == []


def test_a_refused_key_is_marked_invalid(ai_user, fake_llm):
    fake_llm.replies = [providers.KeyRejected()]
    with pytest.raises(gateway.KeyRejected, match="Groq refused your key"):
        gateway.call(ai_user, "chat", USER)
    credential = ai_user.llmcredential_set.get()
    assert credential.status == CredentialStatus.INVALID
    assert LLMCallLog.objects.get().error == "key_rejected"
    with pytest.raises(gateway.NoKey):
        gateway.call(ai_user, "chat", USER)
    assert len(fake_llm.calls) == 1


def test_provider_errors_are_logged_and_raised(ai_user, fake_llm):
    fake_llm.replies = [providers.ProviderError("http_500")]
    with pytest.raises(gateway.ProviderFailed):
        gateway.call(ai_user, "chat", USER)
    log = LLMCallLog.objects.get()
    assert (log.status, log.error) == (CallStatus.ERROR, "http_500")


def test_tool_calls_are_parsed_and_checked(ai_user, fake_llm):
    arguments = json.dumps({"category": "dining", "amount": "120.00"})
    fake_llm.replies = [reply(tool_calls=[RawToolCall("c1", "set_budget", arguments)])]
    result = gateway.call(ai_user, "proposals", USER, tools=[TOOL])
    assert fake_llm.calls[0][3].tools == [TOOL]
    [call] = result.tool_calls
    assert (call.id, call.name, call.arguments) == (
        "c1",
        "set_budget",
        {"category": "dining", "amount": "120.00"},
    )


@pytest.mark.parametrize(
    "name, arguments",
    [
        ("delete_everything", "{}"),
        ("set_budget", '{"category": "dining"}'),
        ("set_budget", '{"category": "dining", "amount": "1", "extra": true}'),
        ("set_budget", '{"category": 5, "amount": "1"}'),
        ("set_budget", "not json"),
    ],
)
def test_invalid_tool_calls_are_rejected(ai_user, fake_llm, name, arguments):
    fake_llm.replies = [reply(tool_calls=[RawToolCall("c1", name, arguments)])]
    with pytest.raises(gateway.InvalidOutput):
        gateway.call(ai_user, "proposals", USER, tools=[TOOL])
    log = LLMCallLog.objects.get()
    assert (log.status, log.error) == (CallStatus.ERROR, "invalid_output")
    assert AIUsage.objects.get(user=ai_user).tokens == 15


def test_json_answers_are_parsed_and_checked(ai_user, fake_llm):
    schema = {
        "type": "object",
        "properties": {"category": {"type": "string", "enum": ["dining", "groceries"]}},
        "required": ["category"],
    }
    fake_llm.replies = [reply('```json\n{"category": "dining"}\n```')]
    result = gateway.call(ai_user, "categorize", USER, response_schema=schema)
    assert result.data == {"category": "dining"}
    assert fake_llm.calls[0][3].json_output is True
    fake_llm.replies = [reply('{"category": "rent"}')]
    with pytest.raises(gateway.InvalidOutput):
        gateway.call(ai_user, "categorize", USER, response_schema=schema)


def test_bad_arguments_are_programming_errors(ai_user, fake_llm):
    with pytest.raises(ValueError):
        gateway.call(ai_user, "nope", USER)
    with pytest.raises(ValueError):
        gateway.call(ai_user, "chat", [{"role": "tool", "content": "x"}])
    with pytest.raises(ValueError):
        gateway.call(ai_user, "chat", [])
    with pytest.raises(ValueError):
        gateway.call(ai_user, "chat", USER, tools=[{"name": "x"}])
    assert fake_llm.calls == []


# --- Conversations with tool results ---


def test_tool_results_go_back_to_the_model(ai_user, fake_llm):
    arguments = json.dumps({"category": "dining", "amount": "120.00"})
    fake_llm.replies = [reply(tool_calls=[RawToolCall("c1", "set_budget", arguments)])]
    first = gateway.call(ai_user, "chat", USER, tools=[TOOL])
    messages = [
        *USER,
        gateway.assistant_message(first),
        gateway.tool_message(first.tool_calls[0], '{"spent": "80.00"}'),
    ]
    fake_llm.replies = [reply("You spent $80.00.")]
    second = gateway.call(ai_user, "chat", messages, tools=[TOOL])
    assert second.text == "You spent $80.00."
    sent = fake_llm.calls[1][3].messages
    assert sent[1] == {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {
                "id": "c1",
                "name": "set_budget",
                "arguments": {"category": "dining", "amount": "120.00"},
            }
        ],
    }
    assert sent[2] == {
        "role": "tool",
        "tool_call_id": "c1",
        "name": "set_budget",
        "content": '{"spent": "80.00"}',
    }


def test_a_missing_tool_call_id_gets_one(ai_user, fake_llm):
    fake_llm.replies = [
        reply(tool_calls=[RawToolCall("", "set_budget", '{"category": "a", "amount": "1"}')])
    ]
    [call] = gateway.call(ai_user, "chat", USER, tools=[TOOL]).tool_calls
    assert call.id == "call_0"


def test_the_scanner_checks_tool_results_too(ai_user, fake_llm):
    messages = [
        *USER,
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"id": "c1", "name": "t", "arguments": {}}],
        },
        {"role": "tool", "tool_call_id": "c1", "name": "t", "content": "card 4111 1111 1111 1111"},
    ]
    with pytest.raises(gateway.Blocked) as blocked:
        gateway.call(ai_user, "chat", messages)
    assert blocked.value.kinds == ["card_number"]
    assert fake_llm.calls == []


@pytest.mark.parametrize(
    "messages",
    [
        # A tool answer that names no earlier call.
        [*USER, {"role": "tool", "tool_call_id": "c9", "name": "t", "content": "{}"}],
        # A tool answer missing its name.
        [
            *USER,
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [{"id": "c1", "name": "t", "arguments": {}}],
            },
            {"role": "tool", "tool_call_id": "c1", "content": "{}"},
        ],
        # Tool call arguments must be a dict.
        [
            *USER,
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [{"id": "c1", "name": "t", "arguments": "{}"}],
            },
        ],
        # Only assistants make tool calls.
        [{"role": "user", "content": "x", "tool_calls": []}],
    ],
)
def test_malformed_tool_turns_are_programming_errors(ai_user, fake_llm, messages):
    with pytest.raises(ValueError):
        gateway.call(ai_user, "chat", messages)
    assert fake_llm.calls == []


def test_provider_tool_call_ids_dont_trip_the_scanner(ai_user, fake_llm):
    """Groq and Anthropic IDs are long opaque tokens that look like API keys to the scanner;
    they're the provider's own and are left out of the scan (found in a live Groq run)."""
    for call_id in (
        "fc_8f14e45fceea167a5a36dedd4bea2543c0ffee11",
        "toolu_01A09q90qw90lq917835lq9x",
    ):
        messages = [
            *USER,
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [{"id": call_id, "name": "t", "arguments": {}}],
            },
            {"role": "tool", "tool_call_id": call_id, "name": "t", "content": '{"spent": "8.00"}'},
        ]
        assert gateway.call(ai_user, "chat", messages).text == "ok"
    # The rest of a tool call is still scanned.
    messages[-2]["tool_calls"][0]["arguments"] = {"q": "4111 1111 1111 1111"}
    with pytest.raises(gateway.Blocked):
        gateway.call(ai_user, "chat", messages)


# --- Pacing against the provider's live limits ---


def limits(headers):
    from apps.ai import ratelimits

    return ratelimits.parse_headers(headers)


TIGHT = {
    "x-ratelimit-limit-tokens": "8000",
    "x-ratelimit-remaining-tokens": "0",
    "x-ratelimit-reset-tokens": "60s",
}


def replied_with(headers, text="ok"):
    from dataclasses import replace

    return replace(reply(text), limits=limits(headers))


def test_limits_from_a_reply_pace_the_next_call(ai_user, fake_llm):
    # 0 of 8,000 tokens left, full in 180s: the next call's ~estimate + 1,200 tokens (the chat
    # on Groq) need about a sixth of the bucket, so it waits ~27s; with a 240s budget that's
    # too long for MAX_WAIT.
    slow = {**TIGHT, "x-ratelimit-reset-tokens": "180s"}
    fake_llm.replies = [replied_with(slow), reply("second")]
    gateway.call(ai_user, "chat", USER, deadline=TimeBudget(240))
    with pytest.raises(gateway.RateLimited) as caught:
        gateway.call(ai_user, "chat", USER, deadline=TimeBudget(240))
    assert len(fake_llm.calls) == 1  # nothing sent the second time
    assert caught.value.provider_label == "Groq" and caught.value.resets_at is not None
    assert "Groq's rate limit is used up for this minute. Try again after" in caught.value.message
    log = LLMCallLog.objects.order_by("-created_at").first()
    assert (log.status, log.error, log.payload) == (CallStatus.RATE_LIMITED, "paced", "")


def test_a_short_wait_is_slept_inside_the_budget(ai_user, fake_llm):
    nearly = {**TIGHT, "x-ratelimit-reset-tokens": "6s"}
    fake_llm.replies = [replied_with(nearly), reply("second")]
    gateway.call(ai_user, "categorize", USER, max_tokens=500, deadline=TimeBudget(60))
    result = gateway.call(ai_user, "categorize", USER, max_tokens=500, deadline=TimeBudget(60))
    assert result.text == "second"
    assert len(fake_llm.sleeps) == 1 and 0 < fake_llm.sleeps[0] < 1


def test_a_wait_past_the_budget_isnt_slept(ai_user, fake_llm):
    nearly = {**TIGHT, "x-ratelimit-reset-tokens": "6s"}
    fake_llm.replies = [replied_with(nearly)]
    gateway.call(ai_user, "categorize", USER, max_tokens=8000)
    clock = iter([0, 59, 59, 59]).__next__
    with pytest.raises(gateway.RateLimited):
        gateway.call(
            ai_user, "categorize", USER, max_tokens=8000, deadline=TimeBudget(60, clock=clock)
        )
    assert fake_llm.sleeps == [] and len(fake_llm.calls) == 1


def test_a_429s_headers_are_remembered_and_name_the_reset(ai_user, fake_llm):
    error = providers.RateLimited(retry_after=45, limits=limits({"retry-after": "45"}))
    fake_llm.replies = [error]
    with pytest.raises(gateway.RateLimited) as caught:
        gateway.call(ai_user, "chat", USER, deadline=TimeBudget(240))
    assert len(fake_llm.calls) == 1  # 45s is over MAX_WAIT
    assert caught.value.resets_at is not None
    # The next call isn't sent until then.
    with pytest.raises(gateway.RateLimited):
        gateway.call(ai_user, "chat", USER, deadline=TimeBudget(240))
    assert len(fake_llm.calls) == 1


def test_limits_are_kept_per_model(ai_user, fake_llm):
    fake_llm.replies = [replied_with(TIGHT), reply("small model")]
    gateway.call(ai_user, "chat", USER)
    assert gateway.call(ai_user, "categorize", USER).text == "small model"


def test_reasoning_effort_goes_only_where_the_provider_takes_it(alice, fake_llm):
    make_key(alice)
    make_key(alice, "anthropic", api_key=ANTHROPIC_KEY)
    make_key(alice, "cloudflare", api_key=CF_TOKEN, account_id=CF_ACCOUNT)
    settings = make_settings(alice, enabled=True)
    gateway.call(alice, "categorize", USER, reasoning="low")
    gateway.call(alice, "chat", USER)
    for provider in ("cloudflare", "anthropic"):
        settings.provider = provider
        settings.save()
        gateway.call(alice, "categorize", USER, reasoning="low")
    settings.provider = "cloudflare"
    settings.task_models = {"categorize": "cloudflare:@cf/meta/llama-3.3-70b-instruct-fp8-fast"}
    settings.save()
    gateway.call(alice, "categorize", USER, reasoning="low")
    efforts = [(call[0], call[3].reasoning_effort) for call in fake_llm.calls]
    # Cloudflare's GPT-OSS models take one; its Llama model doesn't. (The chat goes to
    # Cloudflare first, as a Cloudflare key works.)
    assert efforts == [
        ("groq", "low"),
        ("cloudflare", ""),
        ("cloudflare", "low"),
        ("anthropic", ""),
        ("cloudflare", ""),
    ]


def test_route_names_the_provider_and_model(alice, ai_user):
    assert gateway.route(ai_user, "categorize") == ("groq", "openai/gpt-oss-120b")
    assert gateway.route(alice, "chat") == ("groq", "openai/gpt-oss-120b")
    AISettings.objects.filter(user=alice).update(enabled=False)
    assert gateway.route(alice, "chat") is None


def test_a_caller_may_wait_longer_and_is_told_why(ai_user, fake_llm):
    """The chat allows waits past MAX_WAIT while its budget keeps `reserve` seconds for the
    call; `on_wait` hears each wait first, with the limit that holds it."""
    slow = {**TIGHT, "x-ratelimit-reset-tokens": "180s"}
    fake_llm.replies = [replied_with(slow), reply("second")]
    gateway.call(ai_user, "chat", USER)
    told = []
    result = gateway.call(
        ai_user,
        "chat",
        USER,
        deadline=TimeBudget(200),
        max_wait=900,
        reserve=65,
        on_wait=lambda seconds, reason: told.append((seconds, reason)),
    )
    assert result.text == "second"
    [(seconds, reason)] = told
    assert gateway.MAX_WAIT < seconds == fake_llm.sleeps[0] < 200 - 65
    assert reason.startswith("Your Groq plan allows 8,000 tokens a minute")


def test_a_wait_must_leave_the_callers_reserve(ai_user, fake_llm):
    slow = {**TIGHT, "x-ratelimit-reset-tokens": "180s"}  # ~27s
    fake_llm.replies = [replied_with(slow)]
    gateway.call(ai_user, "chat", USER)
    with pytest.raises(gateway.RateLimited) as caught:
        gateway.call(ai_user, "chat", USER, deadline=TimeBudget(90), max_wait=900, reserve=65)
    assert fake_llm.sleeps == [] and len(fake_llm.calls) == 1
    assert "8,000 tokens a minute" in caught.value.reason


def test_429_backoff_tells_the_caller_too(ai_user, fake_llm):
    fake_llm.replies = [providers.RateLimited(retry_after=30), reply("ok")]
    told = []
    gateway.call(
        ai_user,
        "chat",
        USER,
        deadline=TimeBudget(200),
        max_wait=900,
        reserve=65,
        on_wait=lambda *wait: told.append(wait),
    )
    assert told == [(30, "Groq asked the app to wait before its next request (a rate limit).")]


@pytest.mark.parametrize(
    "provider, kind, limit, words",
    [
        ("groq", "tokens", 8000, "Your Groq plan allows 8,000 tokens a minute, and each AI step"),
        ("groq", "requests", 1000, "Your Groq plan allows 1,000 requests a day."),
        ("anthropic", "output_tokens", 8000, "Your Anthropic plan allows 8,000 output tokens a"),
        ("cloudflare", "tokens", 300000, "Your Cloudflare Workers AI plan allows 300,000 tokens,"),
    ],
)
def test_wait_reasons(provider, kind, limit, words):
    from apps.ai.ratelimits import Bucket

    assert gateway.wait_reason(provider, Bucket(kind, 0, 0, limit)).startswith(words)
    assert "asked the app to wait" in gateway.wait_reason(provider, None)
