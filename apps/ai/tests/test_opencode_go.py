"""OpenCode Go as a fourth provider (decisions.md, "OpenCode Go, zero-retention models only"):
only zero-retention models are offered, the key is checked on Go's model list, calls go to
Go's OpenAI-compatible endpoint with our own User-Agent and an opaque session ID, and it's
never a fallback."""

import uuid

import httpx2
import pytest

from apps.ai import gateway, keycheck, providers, routing
from apps.ai.providers import ProviderRequest, openai_compatible

OPENCODE_KEY = "sk-" + "o" * 44 + "c0de"

# Models OpenCode's Go page lists with retention over 0 days, training, or a renewed-monthly
# agreement (read 2026-12-22): none may ever be offered.
NEVER_OFFERED = {
    "claude-haiku-5-5",
    "gpt-6-luna",
    "gpt-5.6-luna",
    "grok-4.7",
    "gemini-4-argon",
    "muse-ember-1.1",
    "beam-contributor",
    "iceman-contributor-free",
    "subq-savant-1.4-free",
    "deepseek-v4-pro",
    "deepseek-v4.1-flash",
    "deepseek-v4.1-flash-fast",
}


def test_only_zero_retention_models_are_offered():
    offered = routing.all_model_ids(routing.OPENCODE_GO)
    assert offered == {
        "glm-5.4",
        "kimi-k3",
        "qwen4-max",
        "minimax-m4",
        "glm-5.3-flash",
        "minimax-m3.1-flash",
    }
    assert not offered & NEVER_OFFERED
    assert not any(model_id.startswith("deepseek") for model_id in offered)
    assert not any(model_id.startswith("opencode-go/") for model_id in offered)


def test_defaults_are_offered_models_of_the_right_size():
    for size, model_id in routing.DEFAULTS[routing.OPENCODE_GO].items():
        assert routing.model_size(routing.OPENCODE_GO, model_id) == size
    assert routing.default_model(routing.OPENCODE_GO, "chat") == "glm-5.4"
    assert routing.default_model(routing.OPENCODE_GO, "categorize") == "glm-5.3-flash"


def test_never_a_fallback_and_never_falls_back():
    assert routing.OPENCODE_GO not in routing.FALLBACKS
    assert routing.OPENCODE_GO not in routing.FALLBACKS.values()
    assert routing.fallback(routing.OPENCODE_GO, "glm-5.4", "chat") is None


def test_no_reasoning_effort_is_sent():
    assert routing.reasoning_effort(routing.OPENCODE_GO, "glm-5.4", "low") == ""


# --- Key check ---


@pytest.fixture
def answer(monkeypatch):
    class Answer:
        status = 200
        body = b'{"data": [{"id": "glm-5.4"}, {"id": "kimi-k3"}]}'

        def __init__(self):
            self.requests = []

        def __call__(self, url, headers):
            self.requests.append((url, headers))
            return self.status, self.body

    fake = Answer()
    monkeypatch.setattr(keycheck, "_get", fake)
    return fake


def test_key_is_checked_on_gos_model_list(answer):
    keycheck.validate("opencode_go", OPENCODE_KEY)
    url, headers = answer.requests[0]
    assert url == "https://opencode.ai/inference/go/v1/models"
    assert headers["Authorization"] == f"Bearer {OPENCODE_KEY}"
    assert headers["User-Agent"] == "copia/1.0"


@pytest.mark.parametrize("status", [401, 403])
def test_unknown_key_or_no_go_subscription_is_rejected(answer, status):
    # Go answers 401 for a key it doesn't know and 403 for one without a Go subscription.
    answer.status = status
    with pytest.raises(keycheck.Rejected):
        keycheck.validate("opencode_go", OPENCODE_KEY)


@pytest.mark.parametrize("status", [429, 500, 503])
def test_other_answers_are_unreachable(answer, status):
    answer.status = status
    with pytest.raises(keycheck.Unreachable):
        keycheck.validate("opencode_go", OPENCODE_KEY)


def test_list_models(answer):
    assert keycheck.list_models("opencode_go", OPENCODE_KEY) == {"glm-5.4", "kimi-k3"}


# --- Calls ---


class Wire:
    def __init__(self):
        self.status, self.headers, self.requests = 200, {}, []
        self.body = {
            "id": "chatcmpl-1",
            "object": "chat.completion",
            "created": 1766400000,
            "model": "glm-5.4",
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": "About $80."},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
        }

    def __call__(self, request):
        self.requests.append(request)
        return httpx2.Response(self.status, json=self.body, headers=self.headers)


@pytest.fixture
def wire(monkeypatch):
    holder = Wire()
    monkeypatch.setattr(
        providers, "_http_client", lambda: httpx2.Client(transport=httpx2.MockTransport(holder))
    )
    return holder


def go_request(**overrides):
    fields = {
        "model": "glm-5.4",
        "messages": [{"role": "user", "content": "Dining this week?"}],
        "max_tokens": 300,
        "session_id": "3b0b6f0e-0000-5000-8000-000000000000",
    }
    return ProviderRequest(**{**fields, **overrides})


def test_calls_go_to_gos_chat_completions_with_our_headers(wire, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "env-openai-key")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://evil.example.com/v1")
    assert providers.adapter_for("opencode_go") is openai_compatible.complete
    result = openai_compatible.complete("opencode_go", OPENCODE_KEY, "", go_request())
    sent = wire.requests[0]
    assert str(sent.url) == "https://opencode.ai/inference/go/openai/v1/chat/completions"
    assert sent.headers["authorization"] == f"Bearer {OPENCODE_KEY}"
    assert sent.headers["user-agent"] == "copia/1.0"
    assert sent.headers["x-opencode-session"] == "3b0b6f0e-0000-5000-8000-000000000000"
    assert (result.text, result.tokens_in, result.tokens_out) == ("About $80.", 12, 8)


def test_other_providers_get_no_opencode_headers(wire):
    openai_compatible.complete("groq", "gsk_" + "a" * 48, "", go_request(model="x"))
    assert "x-opencode-session" not in wire.requests[0].headers
    assert wire.requests[0].headers["user-agent"] != "copia/1.0"


def test_a_429_without_headers_is_rate_limited(wire):
    # Go's docs name no rate-limit headers; a bare 429 still comes back as a rate limit.
    wire.status, wire.body = 429, {"error": {"message": "limit"}}
    with pytest.raises(providers.RateLimited) as caught:
        openai_compatible.complete("opencode_go", OPENCODE_KEY, "", go_request())
    assert caught.value.retry_after is None
    assert len(wire.requests) == 1


def test_a_403_entitlement_error_is_a_refused_key(wire):
    wire.status = 403
    wire.body = {
        "type": "error",
        "error": {"type": "EntitlementError", "message": "OpenCode Go subscription required."},
    }
    with pytest.raises(providers.KeyRejected):
        openai_compatible.complete("opencode_go", OPENCODE_KEY, "", go_request())


def test_another_go_403_doesnt_mark_the_key_invalid(wire):
    # Go also answers 403 for model access or content policy: the key still works.
    wire.status = 403
    wire.body = {"error": {"type": "invalid_request_error", "message": "Model not available."}}
    with pytest.raises(providers.ProviderError) as caught:
        openai_compatible.complete("opencode_go", OPENCODE_KEY, "", go_request())
    assert not isinstance(caught.value, providers.KeyRejected)
    assert caught.value.code == "http_403"


def test_a_go_403_for_a_used_up_limit_is_a_rate_limit(wire):
    wire.status = 403
    wire.body = {"error": {"type": "error", "message": "Weekly usage limit reached."}}
    with pytest.raises(providers.RateLimited):
        openai_compatible.complete("opencode_go", OPENCODE_KEY, "", go_request())


def test_a_groq_403_is_still_a_refused_key(wire):
    wire.status = 403
    wire.body = {"error": {"type": "invalid_request_error", "message": "Model not available."}}
    with pytest.raises(providers.KeyRejected):
        openai_compatible.complete("groq", "gsk_" + "a" * 48, "", go_request(model="x"))


def test_every_provider_has_a_guide_getter_in_ai_connect_js():
    from pathlib import Path

    from apps.ai import views
    from apps.ai.models import Provider

    script = (Path(__file__).resolve().parents[3] / "static/js/ai_connect.js").read_text()
    guides = views._guides()
    assert [guide["provider"] for guide in guides] == list(Provider.values)
    for guide in guides:
        assert f"get {guide['show']}()" in script, guide["provider"]


class Credential:
    def __init__(self, pk):
        self.pk = pk


def test_session_id_is_stable_opaque_and_only_for_opencode():
    key_row = uuid.uuid4()
    first = gateway.session_id("opencode_go", Credential(key_row), "chat")
    assert first == gateway.session_id("opencode_go", Credential(key_row), "chat")
    assert first != gateway.session_id("opencode_go", Credential(key_row), "categorize")
    assert first != gateway.session_id("opencode_go", Credential(uuid.uuid4()), "chat")
    assert str(key_row) not in first
    assert uuid.UUID(first).version == 5
    assert gateway.session_id("groq", Credential(key_row), "chat") == ""


# --- Through the gateway ---


@pytest.mark.django_db
def test_gateway_sends_go_calls_with_a_session_id(alice, fake_llm):
    from .conftest import make_key, make_settings

    credential = make_key(alice, provider="opencode_go", api_key=OPENCODE_KEY)
    make_settings(alice, enabled=True, provider="opencode_go")
    result = gateway.call(alice, "chat", [{"role": "user", "content": "Dining this week?"}])
    provider, api_key, account_id, request = fake_llm.calls[0]
    assert (provider, api_key, account_id) == ("opencode_go", OPENCODE_KEY, "")
    assert request.model == "glm-5.4"
    assert request.session_id == gateway.session_id("opencode_go", credential, "chat")
    assert result.provider == "opencode_go"


@pytest.mark.django_db
def test_a_go_daily_limit_never_moves_to_another_provider(alice, fake_llm):
    from .conftest import GROQ_KEY, make_key, make_settings

    make_key(alice, provider="opencode_go", api_key=OPENCODE_KEY)
    make_key(alice, provider="groq", api_key=GROQ_KEY)
    make_settings(alice, enabled=True, provider="opencode_go")
    fake_llm.replies = [providers.RateLimited(retry_after=5 * 3600)]
    with pytest.raises(gateway.RateLimited):
        gateway.call(alice, "categorize", [{"role": "user", "content": "Label these."}])
    assert {call[0] for call in fake_llm.calls} == {"opencode_go"}
