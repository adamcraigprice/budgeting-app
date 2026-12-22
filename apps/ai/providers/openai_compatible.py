"""Groq, Cloudflare Workers AI and OpenCode Go through the openai SDK's chat completions API, each
at its own OpenAI-compatible base URL. OpenCode Go serves every Go text model on this API and
translates for the models that speak another one (its Harnesses docs, read 2026-12-22)."""

import dataclasses
import json
import urllib.parse
from datetime import UTC, datetime, timedelta

import openai

from .. import providers, routing
from . import (
    TIMEOUT,
    KeyRejected,
    ProviderError,
    ProviderReply,
    RawToolCall,
    Unreachable,
)

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
WORKERS_AI_BASE_URL = "https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1"
OPENCODE_GO_BASE_URL = "https://opencode.ai/inference/go/openai/v1"
# OpenCode asks clients to send their own name, not a generic SDK name, and Go requires a
# stable `x-opencode-session` per conversation (for routing and its prompt cache).
OPENCODE_USER_AGENT = "copia/1.0"


def base_url(provider, account_id=""):
    if provider == routing.GROQ:
        return GROQ_BASE_URL
    if provider == routing.CLOUDFLARE:
        if not account_id:
            raise KeyRejected("missing_account_id")
        return WORKERS_AI_BASE_URL.format(account_id=urllib.parse.quote(account_id, safe=""))
    if provider == routing.OPENCODE_GO:
        return OPENCODE_GO_BASE_URL
    raise ValueError(f"Not an OpenAI-compatible provider: {provider}")


def headers(provider, session_id=""):
    """Extra headers for a provider's requests: OpenCode Go gets our own User-Agent and the
    conversation's session ID."""
    if provider != routing.OPENCODE_GO:
        return {}
    extra = {"User-Agent": OPENCODE_USER_AGENT}
    if session_id:
        extra["x-opencode-session"] = session_id
    return extra


def client(provider, api_key, account_id="", session_id=""):
    if not api_key:
        raise KeyRejected("missing_key")
    return openai.OpenAI(
        api_key=api_key,
        base_url=base_url(provider, account_id),
        max_retries=0,
        timeout=TIMEOUT,
        http_client=providers._http_client(),
        default_headers=headers(provider, session_id) or None,
    )


def wire_message(message, provider=routing.GROQ):
    """A gateway message in chat completions form: an assistant's tool calls as functions with
    JSON-string arguments, a tool's answer as a "tool" message naming its call. An assistant
    turn with no text sends null content, except to Cloudflare, whose endpoint refuses null
    there (HTTP 400 "Type mismatch of '/messages/N/content'", seen live 2026-11-18) and takes
    an empty string."""
    if message["role"] == "tool":
        return {
            "role": "tool",
            "tool_call_id": message["tool_call_id"],
            "content": message["content"],
        }
    if message.get("tool_calls"):
        return {
            "role": "assistant",
            "content": message["content"] or ("" if provider == routing.CLOUDFLARE else None),
            "tool_calls": [
                {
                    "id": call["id"],
                    "type": "function",
                    "function": {"name": call["name"], "arguments": json.dumps(call["arguments"])},
                }
                for call in message["tool_calls"]
            ],
        }
    return {"role": message["role"], "content": message["content"]}


def build_kwargs(request, provider=routing.GROQ):
    kwargs = {
        "model": request.model,
        "messages": [wire_message(m, provider) for m in request.messages],
        "max_tokens": request.max_tokens,
    }
    if request.tools:
        kwargs["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": tool["name"],
                    "description": tool.get("description", ""),
                    "parameters": tool["parameters"],
                },
            }
            for tool in request.tools
        ]
    if request.json_output:
        kwargs["response_format"] = {"type": "json_object"}
    if request.reasoning_effort:
        kwargs["reasoning_effort"] = request.reasoning_effort
    return kwargs


def parse(response):
    choice = response.choices[0] if response.choices else None
    message = choice.message if choice else None
    tool_calls = [
        RawToolCall(id=call.id or "", name=call.function.name, arguments=call.function.arguments)
        for call in (getattr(message, "tool_calls", None) or [])
        if getattr(call, "function", None) is not None
    ]
    usage = response.usage
    return ProviderReply(
        text=(message.content if message else "") or "",
        tool_calls=tool_calls,
        tokens_in=(usage.prompt_tokens if usage else 0) or 0,
        tokens_out=(usage.completion_tokens if usage else 0) or 0,
        finish_reason=(choice.finish_reason if choice else "") or "",
    )


# Cloudflare's code for "you have used up your daily free allocation of 10,000 neurons" (seen
# live 2026-11-18). Its 429 has no retry-after or rate-limit headers; the allocation resets
# at 00:00 UTC.
WORKERS_AI_DAILY_CODE = 4006


def _cloudflare_daily(body):
    errors = body.get("errors") if isinstance(body, dict) else None
    return any(
        isinstance(error, dict) and error.get("code") == WORKERS_AI_DAILY_CODE
        for error in errors or ()
    )


def seconds_to_utc_midnight(now=None):
    now = now or datetime.now(UTC)
    midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return max(1, int((midnight - now).total_seconds()))


def rate_limited(provider, error):
    """A RateLimited for a 429. Cloudflare's daily allocation says when it frees up only in its
    body, so it's given as a retry-after until 00:00 UTC: the gateway then counts it as a daily
    limit (and falls back), and the next calls aren't sent until then."""
    if provider == routing.CLOUDFLARE and _cloudflare_daily(error.body):
        seconds = seconds_to_utc_midnight()
        return providers.rate_limited({"retry-after": str(seconds)})
    return providers.rate_limited(error.response.headers)


# What an OpenCode Go 403 says when the key itself is the problem: its docs give
# {"type": "error", "error": {"type": "EntitlementError", "message": "OpenCode Go subscription
# required."}} for a key Go doesn't cover.
OPENCODE_KEY_ERRORS = ("entitlement", "authentication", "invalid_api_key", "unauthorized")
OPENCODE_KEY_WORDS = ("subscription", "api key", "invalid key")
OPENCODE_LIMIT_WORDS = ("rate limit", "rate-limit", "rate_limit", "usage limit", "limit reached")


def forbidden(provider, error):
    """The error for an HTTP 403. Groq and Cloudflare send one only for a refused key. OpenCode
    Go also uses 403 for model access and content policy, and may for a used-up limit, so there
    it's a refused key (and the gateway marks the key invalid) only when the body says the key
    or its subscription is the problem."""
    if provider != routing.OPENCODE_GO:
        return KeyRejected()
    kind = str(getattr(error, "type", "") or "").lower()
    message = str(getattr(error, "message", "") or "").lower()
    if any(word in kind for word in OPENCODE_KEY_ERRORS) or any(
        word in message for word in OPENCODE_KEY_WORDS
    ):
        return KeyRejected()
    if any(word in kind or word in message for word in OPENCODE_LIMIT_WORDS):
        return providers.rate_limited(error.response.headers)
    return ProviderError("http_403")


def complete(provider, api_key, account_id, request):
    try:
        raw = client(
            provider, api_key, account_id, request.session_id
        ).chat.completions.with_raw_response.create(**build_kwargs(request, provider))
        response = raw.parse()
    except openai.RateLimitError as error:
        raise rate_limited(provider, error) from None
    except openai.PermissionDeniedError as error:
        raise forbidden(provider, error) from None
    except openai.AuthenticationError:
        raise KeyRejected from None
    except (openai.APITimeoutError, openai.APIConnectionError):
        raise Unreachable from None
    except openai.APIStatusError as error:
        raise ProviderError(f"http_{error.status_code}") from None
    except openai.OpenAIError:
        raise ProviderError from None
    return dataclasses.replace(parse(response), limits=providers.limits_from(raw.headers))
