"""The adapters, against a mock HTTP transport handed to the real SDKs: what goes over the wire,
how answers and errors come back, and that the SDKs' environment fallbacks never apply."""

import json

import httpx2
import pytest

from apps.ai import providers
from apps.ai.providers import ProviderRequest, anthropic_messages, openai_compatible

from .conftest import ANTHROPIC_KEY, CF_ACCOUNT, CF_TOKEN, GROQ_KEY

TOOL = {
    "name": "set_budget",
    "description": "Propose a budget",
    "parameters": {"type": "object", "properties": {"amount": {"type": "string"}}},
}
MESSAGES = [
    {"role": "system", "content": "Be brief."},
    {"role": "user", "content": "Dining this week?"},
]


class Wire:
    """Answers every request with `status` and `body`, or raises `error`; keeps the requests."""

    def __init__(self, status=200, body=None, headers=None, error=None):
        self.status, self.body, self.headers, self.error = status, body or {}, headers or {}, error
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        if self.error:
            raise self.error
        return httpx2.Response(self.status, json=self.body, headers=self.headers)

    @property
    def sent(self):
        return json.loads(self.requests[0].content)


@pytest.fixture
def wire(monkeypatch):
    holder = Wire()
    monkeypatch.setattr(
        providers, "_http_client", lambda: httpx2.Client(transport=httpx2.MockTransport(holder))
    )
    return holder


@pytest.fixture
def env_fallbacks(monkeypatch):
    """Everything the SDKs would read from the environment, pointing somewhere wrong."""
    monkeypatch.setenv("OPENAI_API_KEY", "env-openai-key")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://evil.example.com/v1")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "env-anthropic-key")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "env-anthropic-token")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://evil.example.com")


def chat_completion(message, prompt_tokens=12, completion_tokens=8, finish_reason="stop"):
    return {
        "id": "chatcmpl-1",
        "object": "chat.completion",
        "created": 1761300000,
        "model": "openai/gpt-oss-20b",
        "choices": [{"index": 0, "message": message, "finish_reason": finish_reason}],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        },
    }


def anthropic_message(content, input_tokens=20, output_tokens=9, stop_reason="end_turn"):
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-haiku-5-5",
        "content": content,
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": input_tokens, "output_tokens": output_tokens},
    }


def request(**overrides):
    fields = {"model": "openai/gpt-oss-20b", "messages": MESSAGES, "max_tokens": 300}
    return ProviderRequest(**{**fields, **overrides})


def test_groq_request_and_answer(wire, env_fallbacks):
    wire.body = chat_completion({"role": "assistant", "content": "About $80."})
    result = openai_compatible.complete("groq", GROQ_KEY, "", request(json_output=True))
    sent = wire.requests[0]
    assert str(sent.url) == "https://api.groq.com/openai/v1/chat/completions"
    assert sent.headers["authorization"] == f"Bearer {GROQ_KEY}"
    assert wire.sent["model"] == "openai/gpt-oss-20b"
    assert wire.sent["messages"] == MESSAGES
    assert wire.sent["max_tokens"] == 300
    assert wire.sent["response_format"] == {"type": "json_object"}
    assert "tools" not in wire.sent
    assert (result.text, result.tokens_in, result.tokens_out) == ("About $80.", 12, 8)
    assert result.tool_calls == []


def test_groq_tools_and_tool_calls(wire):
    wire.body = chat_completion(
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "set_budget", "arguments": '{"amount": "120"}'},
                }
            ],
        },
        finish_reason="tool_calls",
    )
    result = openai_compatible.complete("groq", GROQ_KEY, "", request(tools=[TOOL]))
    assert wire.sent["tools"] == [
        {
            "type": "function",
            "function": {
                "name": "set_budget",
                "description": "Propose a budget",
                "parameters": TOOL["parameters"],
            },
        }
    ]
    assert result.text == ""
    assert result.tool_calls == [providers.RawToolCall("call_1", "set_budget", '{"amount": "120"}')]


def test_cloudflare_goes_to_the_users_account(wire, env_fallbacks):
    wire.body = chat_completion({"role": "assistant", "content": "Hi"})
    model = "@cf/meta/llama-3.1-8b-instruct-fast"
    openai_compatible.complete("cloudflare", CF_TOKEN, CF_ACCOUNT, request(model=model))
    sent = wire.requests[0]
    assert str(sent.url) == (
        f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT}/ai/v1/chat/completions"
    )
    assert sent.headers["authorization"] == f"Bearer {CF_TOKEN}"
    assert wire.sent["model"] == model


def test_anthropic_request_and_answer(wire, env_fallbacks):
    wire.body = anthropic_message(
        [
            {"type": "text", "text": "Proposing it."},
            {"type": "tool_use", "id": "toolu_1", "name": "set_budget", "input": {"amount": "120"}},
        ],
        stop_reason="tool_use",
    )
    result = anthropic_messages.complete(
        "anthropic", ANTHROPIC_KEY, "", request(model="claude-haiku-5-5", tools=[TOOL])
    )
    sent = wire.requests[0]
    assert str(sent.url) == "https://api.anthropic.com/v1/messages"
    # This SDK sends the API key as a Bearer token; never the environment's auth token.
    assert sent.headers["authorization"] == f"Bearer {ANTHROPIC_KEY}"
    assert "x-api-key" not in sent.headers
    assert wire.sent["system"] == "Be brief."
    assert wire.sent["messages"] == [{"role": "user", "content": "Dining this week?"}]
    assert wire.sent["max_tokens"] == 300
    assert wire.sent["tools"] == [
        {
            "name": "set_budget",
            "description": "Propose a budget",
            "input_schema": TOOL["parameters"],
        }
    ]
    assert result.text == "Proposing it."
    assert result.tool_calls == [
        providers.RawToolCall("toolu_1", "set_budget", '{"amount": "120"}')
    ]
    assert (result.tokens_in, result.tokens_out, result.finish_reason) == (20, 9, "tool_use")


def openai_call():
    return openai_compatible.complete("groq", GROQ_KEY, "", request())


def anthropic_call():
    return anthropic_messages.complete("anthropic", ANTHROPIC_KEY, "", request())


ERROR_BODY = {"error": {"type": "error", "message": "nope"}}


@pytest.mark.parametrize("call", [openai_call, anthropic_call])
def test_429_is_rate_limited_with_retry_after(wire, call):
    wire.status, wire.body, wire.headers = 429, ERROR_BODY, {"retry-after": "7"}
    with pytest.raises(providers.RateLimited) as caught:
        call()
    assert caught.value.retry_after == 7
    assert len(wire.requests) == 1  # the SDK doesn't retry on its own


@pytest.mark.parametrize("call", [openai_call, anthropic_call])
@pytest.mark.parametrize("status", [401, 403])
def test_refused_keys(wire, call, status):
    wire.status, wire.body = status, ERROR_BODY
    with pytest.raises(providers.KeyRejected):
        call()


@pytest.mark.parametrize("call", [openai_call, anthropic_call])
def test_server_errors(wire, call):
    wire.status, wire.body = 500, ERROR_BODY
    with pytest.raises(providers.ProviderError) as caught:
        call()
    assert caught.value.code == "http_500"
    assert len(wire.requests) == 1


@pytest.mark.parametrize("call", [openai_call, anthropic_call])
def test_network_errors(wire, call):
    wire.error = httpx2.ConnectError("down")
    with pytest.raises(providers.Unreachable):
        call()


def test_an_empty_key_never_falls_back_to_the_environment(wire, env_fallbacks):
    with pytest.raises(providers.KeyRejected):
        openai_compatible.complete("groq", "", "", request())
    with pytest.raises(providers.KeyRejected):
        anthropic_messages.complete("anthropic", "", "", request())
    with pytest.raises(providers.KeyRejected):
        openai_compatible.complete("cloudflare", CF_TOKEN, "", request())
    assert wire.requests == []


def test_cloudflares_daily_allocation_is_a_limit_until_utc_midnight(wire):
    # Seen live: a 429 with no headers, the reason only in the body.
    wire.status = 429
    wire.body = {
        "errors": [
            {
                "message": "AiError: you have used up your daily free allocation of 10,000 neurons",
                "code": 4006,
            }
        ],
        "success": False,
    }
    with pytest.raises(providers.RateLimited) as caught:
        openai_compatible.complete("cloudflare", CF_TOKEN, CF_ACCOUNT, request())
    seconds = caught.value.retry_after
    assert 0 < seconds <= 24 * 3600
    assert caught.value.limits is not None and caught.value.limits.retry_at is not None


def test_another_cloudflare_429_keeps_its_headers(wire):
    wire.status = 429
    wire.body = {"errors": [{"message": "Too many requests", "code": 3040}]}
    with pytest.raises(providers.RateLimited) as caught:
        openai_compatible.complete("cloudflare", CF_TOKEN, CF_ACCOUNT, request())
    assert caught.value.retry_after is None


def test_seconds_to_utc_midnight():
    from datetime import UTC, datetime

    at = datetime(2026, 11, 18, 23, 30, tzinfo=UTC)
    assert openai_compatible.seconds_to_utc_midnight(at) == 1800


def test_retry_after_parsing():
    assert providers.retry_after_seconds({"retry-after": "2.5"}) == 2.5
    assert providers.retry_after_seconds({"retry-after": "Wed, 21 Oct 2026 07:28:00 GMT"}) is None
    assert providers.retry_after_seconds({}) is None
    assert providers.retry_after_seconds({"retry-after": "-1"}) is None


def test_the_root_conftest_blocks_real_clients():
    with pytest.raises(AssertionError, match="LLM provider"):
        openai_call()


# --- Conversations with tool results going back to the model ---

TOOL_TURN = [
    {"role": "system", "content": "Be brief."},
    {"role": "user", "content": "Dining and groceries this week?"},
    {
        "role": "assistant",
        "content": "Looking.",
        "tool_calls": [
            {"id": "call_1", "name": "get_spending", "arguments": {"period": "weekly"}},
            {"id": "call_2", "name": "get_budgets", "arguments": {}},
        ],
    },
    {"role": "tool", "tool_call_id": "call_1", "name": "get_spending", "content": '{"a": 1}'},
    {"role": "tool", "tool_call_id": "call_2", "name": "get_budgets", "content": '{"b": 2}'},
]


@pytest.mark.parametrize(
    "provider, key, account", [("groq", GROQ_KEY, ""), ("cloudflare", CF_TOKEN, CF_ACCOUNT)]
)
def test_openai_compatible_tool_results_go_back(wire, provider, key, account):
    wire.body = chat_completion({"role": "assistant", "content": "About $80."})
    result = openai_compatible.complete(provider, key, account, request(messages=TOOL_TURN))
    assert wire.sent["messages"] == [
        {"role": "system", "content": "Be brief."},
        {"role": "user", "content": "Dining and groceries this week?"},
        {
            "role": "assistant",
            "content": "Looking.",
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "get_spending", "arguments": '{"period": "weekly"}'},
                },
                {
                    "id": "call_2",
                    "type": "function",
                    "function": {"name": "get_budgets", "arguments": "{}"},
                },
            ],
        },
        {"role": "tool", "tool_call_id": "call_1", "content": '{"a": 1}'},
        {"role": "tool", "tool_call_id": "call_2", "content": '{"b": 2}'},
    ]
    assert result.text == "About $80."


def test_openai_compatible_tool_calls_without_text_send_null_content(wire):
    wire.body = chat_completion({"role": "assistant", "content": "Done."})
    messages = [*TOOL_TURN[:2], {**TOOL_TURN[2], "content": ""}, *TOOL_TURN[3:]]
    openai_compatible.complete("groq", GROQ_KEY, "", request(messages=messages))
    assert wire.sent["messages"][2]["content"] is None


def test_cloudflare_tool_calls_without_text_send_empty_content(wire):
    # Cloudflare refuses null content there (HTTP 400, seen live 2026-11-18).
    wire.body = chat_completion({"role": "assistant", "content": "Done."})
    messages = [*TOOL_TURN[:2], {**TOOL_TURN[2], "content": ""}, *TOOL_TURN[3:]]
    openai_compatible.complete("cloudflare", CF_TOKEN, CF_ACCOUNT, request(messages=messages))
    assert wire.sent["messages"][2]["content"] == ""


def test_anthropic_tool_results_go_back_in_one_user_turn(wire):
    wire.body = anthropic_message([{"type": "text", "text": "About $80."}])
    anthropic_messages.complete(
        "anthropic", ANTHROPIC_KEY, "", request(model="claude-haiku-5-5", messages=TOOL_TURN)
    )
    assert wire.sent["system"] == "Be brief."
    assert wire.sent["messages"] == [
        {"role": "user", "content": "Dining and groceries this week?"},
        {
            "role": "assistant",
            "content": [
                {"type": "text", "text": "Looking."},
                {
                    "type": "tool_use",
                    "id": "call_1",
                    "name": "get_spending",
                    "input": {"period": "weekly"},
                },
                {"type": "tool_use", "id": "call_2", "name": "get_budgets", "input": {}},
            ],
        },
        {
            "role": "user",
            "content": [
                {"type": "tool_result", "tool_use_id": "call_1", "content": '{"a": 1}'},
                {"type": "tool_result", "tool_use_id": "call_2", "content": '{"b": 2}'},
            ],
        },
    ]


def test_anthropic_tool_calls_without_text_have_no_empty_text_block(wire):
    wire.body = anthropic_message([{"type": "text", "text": "Done."}])
    messages = [*TOOL_TURN[:2], {**TOOL_TURN[2], "content": ""}, *TOOL_TURN[3:]]
    anthropic_messages.complete(
        "anthropic", ANTHROPIC_KEY, "", request(model="claude-haiku-5-5", messages=messages)
    )
    assert [block["type"] for block in wire.sent["messages"][1]["content"]] == [
        "tool_use",
        "tool_use",
    ]


# --- Rate-limit headers and reasoning effort ---

GROQ_LIMIT_HEADERS = {
    "x-ratelimit-limit-tokens": "8000",
    "x-ratelimit-remaining-tokens": "7596",
    "x-ratelimit-reset-tokens": "3.03s",
    "x-ratelimit-limit-requests": "1000",
    "x-ratelimit-remaining-requests": "999",
    "x-ratelimit-reset-requests": "1m26.4s",
}


def test_a_replys_rate_limit_headers_come_back(wire):
    wire.body = chat_completion({"role": "assistant", "content": "ok"})
    wire.headers = GROQ_LIMIT_HEADERS
    result = openai_call()
    kinds = {bucket.kind: bucket.remaining for bucket in result.limits.buckets}
    assert kinds == {"requests": 999, "tokens": 7596}


def test_anthropic_rate_limit_headers_come_back(wire):
    wire.body = anthropic_message([{"type": "text", "text": "ok"}])
    wire.headers = {
        "anthropic-ratelimit-output-tokens-limit": "10000",
        "anthropic-ratelimit-output-tokens-remaining": "9000",
        "anthropic-ratelimit-output-tokens-reset": "2027-01-15T08:00:06Z",
    }
    result = anthropic_call()
    assert [bucket.kind for bucket in result.limits.buckets] == ["output_tokens"]


@pytest.mark.parametrize("call", [openai_call, anthropic_call])
def test_a_429s_rate_limit_headers_come_back(wire, call):
    wire.status, wire.body = 429, ERROR_BODY
    wire.headers = {**GROQ_LIMIT_HEADERS, "x-ratelimit-remaining-tokens": "0", "retry-after": "9"}
    with pytest.raises(providers.RateLimited) as caught:
        call()
    assert caught.value.retry_after == 9
    assert caught.value.limits.retry_at is not None
    assert {b.kind: b.remaining for b in caught.value.limits.buckets}["tokens"] == 0


def test_reasoning_effort_is_sent_only_when_asked(wire):
    wire.body = chat_completion({"role": "assistant", "content": "ok"})
    openai_compatible.complete("groq", GROQ_KEY, "", request(reasoning_effort="low"))
    openai_compatible.complete("groq", GROQ_KEY, "", request())
    first, second = (json.loads(r.content) for r in wire.requests)
    assert first["reasoning_effort"] == "low"
    assert "reasoning_effort" not in second
