"""Anthropic through the official anthropic SDK's Messages API."""

import json

import anthropic

from .. import providers
from . import (
    TIMEOUT,
    KeyRejected,
    ProviderError,
    ProviderReply,
    RateLimited,
    RawToolCall,
    Unreachable,
    retry_after_seconds,
)

BASE_URL = "https://api.anthropic.com"


def client(api_key):
    if not api_key:
        raise KeyRejected("missing_key")
    return anthropic.Anthropic(
        api_key=api_key,
        base_url=BASE_URL,
        max_retries=0,
        timeout=TIMEOUT,
        http_client=providers._http_client(),
        # No tracing spans: they could carry prompt content.
        open_telemetry=False,
    )


def build_kwargs(request):
    system = "\n\n".join(m["content"] for m in request.messages if m["role"] == "system")
    kwargs = {
        "model": request.model,
        "max_tokens": request.max_tokens,
        "messages": [
            {"role": m["role"], "content": m["content"]}
            for m in request.messages
            if m["role"] != "system"
        ],
    }
    if system:
        kwargs["system"] = system
    if request.tools:
        kwargs["tools"] = [
            {
                "name": tool["name"],
                "description": tool.get("description", ""),
                "input_schema": tool["parameters"],
            }
            for tool in request.tools
        ]
    return kwargs


def parse(response):
    texts, tool_calls = [], []
    for block in response.content or []:
        if block.type == "text":
            texts.append(block.text)
        elif block.type == "tool_use":
            tool_calls.append(
                RawToolCall(id=block.id, name=block.name, arguments=json.dumps(block.input))
            )
    usage = response.usage
    return ProviderReply(
        text="".join(texts),
        tool_calls=tool_calls,
        tokens_in=(usage.input_tokens if usage else 0) or 0,
        tokens_out=(usage.output_tokens if usage else 0) or 0,
        finish_reason=response.stop_reason or "",
    )


def complete(provider, api_key, account_id, request):
    try:
        response = client(api_key).messages.create(**build_kwargs(request))
    except anthropic.RateLimitError as error:
        raise RateLimited(retry_after_seconds(error.response.headers)) from None
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError):
        raise KeyRejected from None
    except (anthropic.APITimeoutError, anthropic.APIConnectionError):
        raise Unreachable from None
    except anthropic.APIStatusError as error:
        raise ProviderError(f"http_{error.status_code}") from None
    except anthropic.AnthropicError:
        raise ProviderError from None
    return parse(response)
