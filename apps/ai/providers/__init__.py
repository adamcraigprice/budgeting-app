"""Provider adapters: the only modules that import an LLM SDK (tests/test_import_guards.py).
The gateway hands an adapter a `ProviderRequest` and gets back a `ProviderReply` or one of the
errors below; nothing here knows about users, caps, the scanner or the log.

Every client is built with the user's own key and an explicit base URL, so the SDKs' own
fallbacks to keys, tokens and base URLs in environment variables never apply
(apps/ai/tests/test_providers.py sets them all and checks). SDK retries are off: the gateway
does its own 429 backoff inside the request's time budget. Tests replace `_http_client` (the
root conftest makes it fail, so no test reaches a provider)."""

from dataclasses import dataclass, field

from .. import routing

# Seconds one provider request may take before it counts as unreachable.
TIMEOUT = 60


@dataclass(frozen=True)
class ProviderRequest:
    model: str
    # [{"role": "system" | "user" | "assistant", "content": str}, ...]; an assistant message
    # may carry "tool_calls": [{"id", "name", "arguments": dict}], answered by
    # {"role": "tool", "tool_call_id", "name", "content": str} messages (gateway.tool_message).
    messages: list
    max_tokens: int
    # [{"name", "description", "parameters": JSON Schema}, ...]
    tools: list = field(default_factory=list)
    # Ask for a single JSON object as the answer (OpenAI-compatible providers enforce it).
    json_output: bool = False
    # "low" / "medium" / "high" for reasoning models whose provider takes `reasoning_effort`
    # (routing.reasoning_effort decides); "" leaves the provider's default.
    reasoning_effort: str = ""
    # A stable, opaque ID for providers that route and cache by one (OpenCode Go requires
    # `x-opencode-session`); the gateway gives one per saved key and task. "" sends none.
    session_id: str = ""


@dataclass(frozen=True)
class RawToolCall:
    id: str
    name: str
    # The arguments as the provider sent them: a JSON string.
    arguments: str


@dataclass(frozen=True)
class ProviderReply:
    text: str
    tool_calls: list
    tokens_in: int
    tokens_out: int
    finish_reason: str = ""
    # What the response's rate-limit headers said (ratelimits.Limits), when they said anything.
    limits: object = None


# `finish_reason` when the answer stopped at `max_tokens`: OpenAI-style providers, Anthropic.
CUT_OFF = frozenset({"length", "max_tokens"})


class ProviderError(Exception):
    """The provider didn't answer usefully. `code` is a short label for the call log."""

    code = "provider_error"

    def __init__(self, code=None):
        super().__init__(code or self.code)
        if code:
            self.code = code


class Unreachable(ProviderError):
    code = "unreachable"


class KeyRejected(ProviderError):
    code = "key_rejected"


class RateLimited(ProviderError):
    code = "rate_limited"

    def __init__(self, retry_after=None, limits=None):
        super().__init__()
        # Seconds the provider asked us to wait, when it said.
        self.retry_after = retry_after
        # The 429's rate-limit headers (ratelimits.Limits), when it sent any.
        self.limits = limits


def rate_limited(headers):
    """A RateLimited for a 429 with these response headers."""
    from .. import ratelimits

    return RateLimited(retry_after_seconds(headers), ratelimits.parse_headers(headers))


def limits_from(headers):
    from .. import ratelimits

    return ratelimits.parse_headers(headers)


def retry_after_seconds(headers):
    """The Retry-After header as seconds, or None (missing, a date, or nonsense)."""
    value = (headers or {}).get("retry-after")
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return None
    return seconds if seconds >= 0 else None


def _http_client():
    """The HTTP client the SDKs use; None means their default. Tests replace this."""
    return None


def adapter_for(provider):
    from . import anthropic_messages, openai_compatible

    if provider in (routing.GROQ, routing.CLOUDFLARE, routing.OPENCODE_GO):
        return openai_compatible.complete
    if provider == routing.ANTHROPIC:
        return anthropic_messages.complete
    raise ValueError(f"Unknown provider: {provider}")
