"""Anthropic through the official anthropic SDK's Messages API."""

import dataclasses
import json

import anthropic

from .. import providers
from . import (
    TIMEOUT,
    KeyRejected,
    ProviderError,
    ProviderReply,
    RawToolCall,
    Unreachable,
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


def wire_messages(messages):
    """Gateway messages in Messages API form: the system prompt goes separately, an assistant's
    tool calls become tool_use blocks, and the tools' answers become tool_result blocks in one
    user turn (consecutive answers share it, as the API requires)."""
    wired = []
    for message in messages:
        role = message["role"]
        if role == "system":
            continue
        if role == "tool":
            block = {
                "type": "tool_result",
                "tool_use_id": message["tool_call_id"],
                "content": message["content"],
            }
            last = wired[-1] if wired else None
            if last and last["role"] == "user" and isinstance(last["content"], list):
                last["content"].append(block)
            else:
                wired.append({"role": "user", "content": [block]})
        elif message.get("tool_calls"):
            blocks = [{"type": "text", "text": message["content"]}] if message["content"] else []
            blocks += [
                {
                    "type": "tool_use",
                    "id": call["id"],
                    "name": call["name"],
                    "input": call["arguments"],
                }
                for call in message["tool_calls"]
            ]
            wired.append({"role": "assistant", "content": blocks})
        else:
            wired.append({"role": role, "content": message["content"]})
    return wired


def build_kwargs(request):
    system = "\n\n".join(m["content"] for m in request.messages if m["role"] == "system")
    kwargs = {
        "model": request.model,
        "max_tokens": request.max_tokens,
        "messages": wire_messages(request.messages),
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
        raw = client(api_key).messages.with_raw_response.create(**build_kwargs(request))
        response = raw.parse()
    except anthropic.RateLimitError as error:
        raise providers.rate_limited(error.response.headers) from None
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError):
        raise KeyRejected from None
    except (anthropic.APITimeoutError, anthropic.APIConnectionError):
        raise Unreachable from None
    except anthropic.APIStatusError as error:
        raise ProviderError(f"http_{error.status_code}") from None
    except anthropic.AnthropicError:
        raise ProviderError from None
    return dataclasses.replace(parse(response), limits=providers.limits_from(raw.headers))
