"""The only path to an LLM. `call(user, task, messages)` checks AI is on, resolves the task's
provider and model (routing defaults, then the user's picks), loads the user's own key, caps
the request's output tokens and the user's monthly tokens, runs the redaction scanner on the
whole outbound payload (any match blocks the call and is logged with its pattern types only),
paces the call against the provider's live rate limits (`ratelimits`: a short wait inside the
request's time budget, or a clear "used up until …" error without sending), calls the provider
with backoff on 429s inside the request's time budget, checks tool calls
and JSON answers against strict schemas, and logs a redacted copy of what was sent and
received. Every call, sent or not, leaves an `LLMCallLog` row the user sees on the AI activity
page. No key ever comes from settings or the environment.

A call refused for a daily limit (a reset more than DAILY_WAIT away) goes once to the other
free provider (`routing.fallback`: Groq and Cloudflare, the same weights where both serve them)
when the user holds a working key for it; its rows name the provider that ran out
(`LLMCallLog.fallback_from`). Anthropic is never a fallback.

`model_override(provider, model)` (DEBUG only, for `manage.py ai_eval`) sends every call in
its block to that model, still with the user's own key for that provider."""

import contextvars
import json
import logging
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import formats, timezone

from apps.core import dates

from . import providers, ratelimits, routing, scanner, services
from .models import AIUsage, CallStatus, CredentialStatus, LLMCallLog, LLMCredential, Provider
from .schema import SchemaError, validate

logger = logging.getLogger(__name__)

ROLES = {"system", "user", "assistant", "tool"}
# 429 handling and pacing: up to this many retries, each wait (or a wait for the provider's
# limits to refill before sending) at most MAX_WAIT seconds unless the caller allows longer
# (`max_wait`: the chat waits as long as its own time budget allows), and never a wait that
# would leave less than SAFETY_MARGIN seconds (or the caller's `reserve`) of its TimeBudget.
MAX_RETRIES = 2
MAX_WAIT = 20.0
SAFETY_MARGIN = 5.0
# Rough characters per token, for the cap check before a call (counted low on purpose, so
# the estimate runs high).
CHARS_PER_TOKEN = 3

_sleep = time.sleep
_clock = time.monotonic


class GatewayError(Exception):
    """A call that didn't produce an answer. `message` is safe to show the user."""

    message = "The AI couldn't answer just now."
    # The user can fix it themselves: `health.trouble` has the button.
    fixable = False

    def __init__(self, message=None):
        super().__init__(message or self.message)
        if message:
            self.message = message


class AIOff(GatewayError):
    message = "AI is off. Turn it on in AI settings to use this."


class NoKey(GatewayError):
    message = "Add a working key in AI settings to use AI."
    fixable = True


class OverCap(GatewayError):
    message = "You've reached your monthly AI limit. Raise it on the Activity page or wait."
    fixable = True


class Blocked(GatewayError):
    message = (
        "Nothing was sent: the request contained something that looks like {kinds}. "
        "Remove it and try again."
    )

    def __init__(self, kinds):
        labels = ", ".join(scanner.LABELS.get(kind, kind) for kind in kinds)
        super().__init__(self.message.format(kinds=labels))
        self.kinds = kinds


class RateLimited(GatewayError):
    """The provider's rate limit is used up. `provider_label` names the provider,
    `resets_at` (an aware datetime, or None when it didn't say) is when it should be free
    again, and `reason` says which limit holds it ("Your Groq plan allows 8,000 tokens a
    minute …")."""

    message = "Your AI provider's rate limit is used up for now. Try again in a minute or two."

    def __init__(self, provider="", resets_at=None, reason=""):
        self.provider_label = Provider(provider).label if provider else "Your AI provider"
        self.resets_at = resets_at
        self.reason = reason or wait_reason(provider, None)
        super().__init__(limit_message(self.provider_label, resets_at))


# What each provider's buckets cover, where it's known: Groq's tokens are per minute and its
# requests per day (seen on a live response); Anthropic's limits are all per minute.
WINDOWS = {
    ("groq", ratelimits.TOKENS): "a minute",
    ("groq", ratelimits.REQUESTS): "a day",
    ("anthropic", ratelimits.REQUESTS): "a minute",
    ("anthropic", ratelimits.TOKENS): "a minute",
    ("anthropic", ratelimits.INPUT_TOKENS): "a minute",
    ("anthropic", ratelimits.OUTPUT_TOKENS): "a minute",
}
UNITS = {
    ratelimits.REQUESTS: "requests",
    ratelimits.TOKENS: "tokens",
    ratelimits.INPUT_TOKENS: "input tokens",
    ratelimits.OUTPUT_TOKENS: "output tokens",
}


def wait_reason(provider, bucket):
    """Why a call waits, in words: "Your Groq plan allows 8,000 tokens a minute, and each AI
    step is counted against it up front. Waiting for it to refill." (the bucket that holds
    it, from `ratelimits.wait_for`), or a plainer line when the provider only said to wait."""
    label = Provider(provider).label if provider else "Your AI provider"
    if bucket is None or not bucket.limit:
        return f"{label} asked the app to wait before its next request (a rate limit)."
    window = WINDOWS.get((provider, bucket.kind))
    allows = f"{int(bucket.limit):,} {UNITS[bucket.kind]}" + (f" {window}" if window else "")
    if bucket.kind == ratelimits.REQUESTS:
        return f"Your {label} plan allows {allows}. Waiting for it to refill."
    return (
        f"Your {label} plan allows {allows}, and each AI step is counted against it up front. "
        "Waiting for it to refill."
    )


def local_time(moment):
    """A reset time as people read it here: "10:32 a.m.", with the date when it isn't today."""
    local = timezone.localtime(moment)
    shown = formats.time_format(local, "TIME_FORMAT")
    if local.date() != timezone.localdate():
        shown = f"{formats.date_format(local, 'MONTH_DAY_FORMAT')}, {shown}"
    return shown


def limit_used_up(label, resets_at):
    """ "Groq's rate limit is used up for this minute." (or "for now" for a longer wait)."""
    soon = resets_at is not None and (resets_at - timezone.now()).total_seconds() <= 90
    return f"{label}'s rate limit is used up {'for this minute' if soon else 'for now'}."


def sentence(text):
    """Ends text with one full stop ("10:32 a.m." already has one)."""
    return text if text.endswith(".") else f"{text}."


def limit_message(label, resets_at):
    if resets_at is None:
        return f"{limit_used_up(label, None)} Try again in a minute or two."
    return f"{limit_used_up(label, resets_at)} " + sentence(
        f"Try again after {local_time(resets_at)}"
    )


class KeyRejected(GatewayError):
    message = "Your provider refused your key. Replace it in AI settings."
    fixable = True


class InvalidOutput(GatewayError):
    message = "The AI's answer wasn't in the expected format. Try again."


class CutOff(InvalidOutput):
    """Not a wrong answer: the model ran out of room (`max_tokens`, thinking included) before it
    finished one. Asking for less at once can work."""

    message = (
        "The AI ran out of room before it finished answering. Try again, or pick another model "
        "in AI settings."
    )


class ProviderFailed(GatewayError):
    message = "The AI provider didn't answer. Try again shortly."


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass(frozen=True)
class Result:
    text: str
    provider: str
    model: str
    tokens_in: int
    tokens_out: int
    log_id: object
    tool_calls: list = field(default_factory=list)
    # The parsed answer when the caller asked for JSON.
    data: object = None
    # The provider whose daily limit sent this call to `provider` ("" when it didn't fall back).
    fallback_from: str = ""
    # The model ran out of room (`max_tokens`, thinking included), so `text` stops where it was.
    cut_off: bool = False


def _check_messages(messages):
    """Messages are `{"role": system|user|assistant, "content": str}`. In a conversation with
    tools, an assistant message may also carry the `tool_calls` it made (`assistant_message`),
    and each call's answer follows as `{"role": "tool", "tool_call_id", "name", "content"}`
    (`tool_message`), naming a call an earlier assistant message made."""
    if not messages:
        raise ValueError("A call needs at least one message.")
    called = set()
    for message in messages:
        role = message.get("role") if isinstance(message, dict) else None
        if role not in ROLES:
            raise ValueError("Messages are {'role': system|user|assistant|tool, 'content': str}.")
        keys = set(message)
        if role == "tool":
            if keys != {"role", "tool_call_id", "name", "content"}:
                raise ValueError("Tool messages are {'role', 'tool_call_id', 'name', 'content'}.")
            if message["tool_call_id"] not in called:
                raise ValueError("A tool message must answer an earlier assistant tool call.")
        elif role == "assistant" and "tool_calls" in message:
            if keys != {"role", "content", "tool_calls"}:
                raise ValueError("Assistant messages are {'role', 'content', 'tool_calls'}.")
            for tool_call in message["tool_calls"]:
                if set(tool_call) != {"id", "name", "arguments"} or not isinstance(
                    tool_call["arguments"], dict
                ):
                    raise ValueError("Tool calls are {'id', 'name', 'arguments': dict}.")
                called.add(tool_call["id"])
        elif keys != {"role", "content"}:
            raise ValueError("Messages are {'role': system|user|assistant, 'content': str}.")
        if not isinstance(message["content"], str):
            raise ValueError("Message content must be text.")


def assistant_message(result):
    """The assistant's turn from a `Result`, to send back with the tools' answers."""
    message = {"role": "assistant", "content": result.text}
    if result.tool_calls:
        message["tool_calls"] = [
            {"id": call.id, "name": call.name, "arguments": call.arguments}
            for call in result.tool_calls
        ]
    return message


def tool_message(tool_call, content):
    """A tool's answer to `tool_call` (a `ToolCall`), as text (usually JSON)."""
    return {
        "role": "tool",
        "tool_call_id": tool_call.id,
        "name": tool_call.name,
        "content": content,
    }


def _check_tools(tools):
    for tool in tools:
        if set(tool) - {"name", "description", "parameters"} or "parameters" not in tool:
            raise ValueError("Tools are {'name', 'description', 'parameters': JSON Schema}.")


def _credential(user, provider):
    return (
        LLMCredential.objects.for_user(user)
        .filter(provider=provider, status=CredentialStatus.CONNECTED)
        .first()
    )


def route(user, task):
    """(provider, model) a call for `task` would use for this user, or None (AI off or no
    working key)."""
    current = services.settings_for(user)
    if not current.enabled:
        return None
    provider, model, credential = _route(user, current, task)
    return (provider, model) if credential is not None else None


# (provider, model) every call goes to inside `model_override`.
_override = contextvars.ContextVar("ai_model_override", default=None)


@contextmanager
def model_override(provider, model):
    """DEBUG only (the AI eval): every call in the block, for any task, goes to `model` on
    `provider` with the user's own working key for that provider (NoKey without one). The
    rest of `call` (AI on, caps, scanner, pacing, logs) is unchanged."""
    if not settings.DEBUG:
        raise RuntimeError("model_override only runs with DEBUG on.")
    if provider not in Provider.values or not model:
        raise ValueError("Unknown provider or empty model ID.")
    token = _override.set((provider, model))
    try:
        yield
    finally:
        _override.reset(token)


def _route(user, current, task):
    """(provider, model, credential) for a task: `routing.pick`'s (or `model_override`'s)."""
    forced = _override.get()
    if forced is not None:
        provider, model = forced
        return provider, model, _credential(user, provider)
    provider, model = routing.pick(
        current.provider, current.task_models, task, services.connected_models(user)
    )
    return provider, model, _credential(user, provider)


def _month_start(now=None):
    return timezone.localdate(now).replace(day=1)


def next_month():
    """The day the monthly limit starts over."""
    return (_month_start() + timedelta(days=32)).replace(day=1)


def tokens_this_month(user):
    usage = AIUsage.objects.filter(user=user, month=_month_start()).first()
    return usage.tokens if usage else 0


def estimate_tokens(payload):
    return len(json.dumps(payload, ensure_ascii=False)) // CHARS_PER_TOKEN + 1


def _record_usage(user, tokens_in, tokens_out):
    month = _month_start()
    with transaction.atomic():
        AIUsage.objects.get_or_create(user=user, month=month)
        AIUsage.objects.filter(user=user, month=month).update(
            tokens_in=F("tokens_in") + tokens_in,
            tokens_out=F("tokens_out") + tokens_out,
            requests=F("requests") + 1,
        )


def _log(user, provider, model, task, status, **fields):
    return LLMCallLog.objects.create(
        user=user, provider=provider, model=model, task=task, status=status, **fields
    )


def _scannable(payload):
    """The payload as the scanner checks it: tool call IDs are the provider's own opaque
    tokens ("call_8f14e45fceea167a…", "toolu_01A09q…"), which look like API keys, and carry
    none of the user's data, so they're left out. Everything else is scanned."""
    messages = []
    for message in payload["messages"]:
        message = {key: value for key, value in message.items() if key != "tool_call_id"}
        if "tool_calls" in message:
            message["tool_calls"] = [
                {key: value for key, value in call.items() if key != "id"}
                for call in message["tool_calls"]
            ]
        messages.append(message)
    return {**payload, "messages": messages}


def _dump(value):
    return json.dumps(scanner.redact_payload(value), ensure_ascii=False)


def _can_wait(wait, deadline, max_wait=MAX_WAIT, reserve=SAFETY_MARGIN):
    return wait <= max_wait and (deadline is None or deadline.remaining() - wait > reserve)


def _resets_at(wait):
    return timezone.now() + timedelta(seconds=wait) if wait > 0 else None


class _Paced(Exception):
    """The provider's limits won't refill in time for this request; nothing was sent."""

    def __init__(self, wait, reason):
        super().__init__()
        self.wait = wait
        self.reason = reason


def _wait(seconds, reason, on_wait):
    """Sleeps, telling the caller first (`on_wait(seconds, reason)`, so a page can show it)."""
    if on_wait is not None:
        on_wait(seconds, reason)
    _sleep(seconds)


def _pace(user, provider, model, input_tokens, output_tokens, deadline, waits):
    """Waits for the provider's limits to hold this call when the wait fits the caller's
    `waits` (max_wait, reserve, on_wait) and time budget; raises _Paced when it doesn't."""
    max_wait, reserve, on_wait = waits
    wait, bucket = ratelimits.wait_for(user, provider, model, input_tokens, output_tokens)
    if wait <= 0:
        return
    reason = wait_reason(provider, bucket)
    if not _can_wait(wait, deadline, max_wait, reserve):
        raise _Paced(wait, reason)
    _wait(wait, reason, on_wait)


def _send(user, provider, credential, request, deadline, waits):
    """The provider's reply, retrying 429s while the wait fits the time budget. What every
    response (429s too) says about the limits is remembered for pacing the next call."""
    max_wait, reserve, on_wait = waits
    adapter = providers.adapter_for(provider)
    attempt = 0
    while True:
        try:
            reply = adapter(provider, credential.api_key, credential.account_id, request)
        except providers.RateLimited as error:
            ratelimits.remember(user, provider, request.model, error.limits)
            # Exponential (1s, 2s) unless the provider said how long; a longer ask than
            # max_wait (a daily limit) isn't worth holding the request for.
            wait = 2**attempt if error.retry_after is None else error.retry_after
            if attempt >= MAX_RETRIES or not _can_wait(wait, deadline, max_wait, reserve):
                raise
            attempt += 1
            _wait(wait, wait_reason(provider, None), on_wait)
            continue
        ratelimits.remember(user, provider, request.model, reply.limits)
        return reply


# Namespace for the session IDs sent to providers that ask for one (OpenCode Go).
SESSION_NAMESPACE = uuid.UUID("6f3c1f0e-8d2b-4b7a-9a51-3c0d7e2f4a10")


def session_id(provider, credential, task):
    """The `x-opencode-session` for a call: stable per saved key and task, so OpenCode Go
    routes the same kind of call alike and reuses its prompt cache, and opaque (a hash of the
    key's row ID, not the key, the user or anything they wrote). "" for other providers."""
    if provider != routing.OPENCODE_GO:
        return ""
    return str(uuid.uuid5(SESSION_NAMESPACE, f"{credential.pk}:{task}"))


def _parse_tool_calls(raw_calls, tools):
    schemas = {tool["name"]: tool["parameters"] for tool in tools}
    calls = []
    for index, raw in enumerate(raw_calls):
        if raw.name not in schemas:
            raise InvalidOutput
        try:
            arguments = json.loads(raw.arguments or "{}")
            validate(schemas[raw.name], arguments)
        except (ValueError, SchemaError):
            raise InvalidOutput from None
        # Some OpenAI-compatible providers leave the id out; the answer must still name it.
        calls.append(ToolCall(id=raw.id or f"call_{index}", name=raw.name, arguments=arguments))
    return calls


def _parse_json(text, response_schema):
    body = text.strip()
    if body.startswith("```"):
        body = body.strip("`").removeprefix("json").strip()
    try:
        data = json.loads(body)
        if response_schema is not None:
            validate(response_schema, data)
    except (ValueError, SchemaError):
        raise InvalidOutput from None
    return data


def call(
    user,
    task,
    messages,
    *,
    tools=None,
    max_tokens=None,
    json_output=False,
    response_schema=None,
    deadline=None,
    reasoning=None,
    max_wait=None,
    reserve=None,
    on_wait=None,
):
    """Sends one request for `task` with the user's own key and returns a `Result`, or raises
    a `GatewayError` (its `message` is fit to show). `messages` are
    `{"role", "content"}` dicts built only from cleaned fields (in a tool conversation, plus
    `assistant_message(result)` and `tool_message(call, content)` turns); `tools` are
    `{"name", "description", "parameters"}` with strict JSON Schemas; `json_output` (or a
    `response_schema`) asks for one JSON object and checks it; `deadline` is the request's
    `core.timebudget.TimeBudget`, so pacing and 429 backoff never outlive it; `reasoning`
    ("low", "medium", "high") sets a reasoning model's effort where its provider takes one;
    `max_wait` (seconds, default MAX_WAIT) is the longest wait for the provider's limits this
    caller will sit through, `reserve` (default SAFETY_MARGIN) the seconds of `deadline` a
    wait must leave, and `on_wait(seconds, reason)` is told before each such wait. A longer
    wait raises `RateLimited` (with `resets_at` and `reason`) without sending, unless it's a
    daily limit and the other free provider can take the call (`Result.fallback_from`)."""
    waits = (
        MAX_WAIT if max_wait is None else max_wait,
        SAFETY_MARGIN if reserve is None else reserve,
        on_wait,
    )
    if task not in routing.TASKS_BY_KEY:
        raise ValueError(f"Unknown AI task: {task}")
    tools = list(tools or [])
    _check_messages(messages)
    _check_tools(tools)
    json_output = json_output or response_schema is not None

    current = services.settings_for(user)
    if not current.enabled:
        raise AIOff
    provider, model, credential = _route(user, current, task)
    if credential is None:
        raise NoKey
    payload = {"messages": messages, "tools": tools}
    estimate = estimate_tokens(payload)
    _check_cap(user, current, provider, model, task, estimate, max_tokens)

    kinds = scanner.kinds(_scannable(payload))
    if kinds:
        _log(user, provider, model, task, CallStatus.BLOCKED, blocked_kinds=",".join(kinds))
        logger.warning("LLM call blocked: user=%s task=%s kinds=%s", user.pk, task, ",".join(kinds))
        raise Blocked(kinds)

    attempt = _Attempt(
        user,
        task,
        payload,
        estimate,
        max_tokens,
        json_output,
        response_schema,
        reasoning,
        deadline,
        waits,
    )
    second = _fallback_route(user, provider, model)
    try:
        return attempt.run(provider, model, credential, quiet_daily=second is not None)
    except RateLimited as error:
        if second is None or not is_daily(error):
            raise
        first = error
    _check_cap(user, current, second[0], second[1], task, estimate, max_tokens)
    try:
        return attempt.run(*second, fallback_from=provider)
    except RateLimited as error:
        # Both used up: say whichever frees up first (a known reset beats an unknown one).
        raise min((first, error), key=_reset_order) from None


# A refusal whose limit resets further off than this is a daily (or longer) limit: the chat
# would give up rather than wait (chat.MAX_TURN_WAIT), so the call goes to the fallback.
DAILY_WAIT = 15 * 60


def is_daily(error):
    """Whether a RateLimited is for a limit that won't free up within DAILY_WAIT. An unknown
    reset (a 429 that never said) isn't counted: it's usually a minute's limit."""
    if error.resets_at is None:
        return False
    return (error.resets_at - timezone.now()).total_seconds() > DAILY_WAIT


def _reset_order(error):
    return (error.resets_at is None, error.resets_at or timezone.now())


def _fallback_route(user, provider, model):
    """(provider, model, credential) a daily-limited call retries on, or None: never inside
    `model_override` (the eval measures one model) and only with the user's own working key."""
    if _override.get() is not None:
        return None
    other = routing.fallback(provider, model, services.connected_models(user))
    return (*other, _credential(user, other[0])) if other else None


def _check_cap(user, current, provider, model, task, estimate, max_tokens):
    limit = routing.max_tokens(task, max_tokens, provider)
    if tokens_this_month(user) + estimate + limit > current.monthly_token_cap:
        _log(user, provider, model, task, CallStatus.OVER_CAP)
        raise OverCap(
            "You've reached your monthly AI limit. Raise it on the Activity page, or wait: it "
            f"starts over on {dates.full(next_month())}."
        )


@dataclass
class _Attempt:
    """One request sent to one provider: pacing, sending, logging and parsing. `call` runs it
    once, and again on the fallback provider after a daily limit."""

    user: object
    task: str
    payload: dict
    estimate: int
    max_tokens: object
    json_output: bool
    response_schema: object
    reasoning: object
    deadline: object
    waits: tuple

    def run(self, provider, model, credential, fallback_from="", quiet_daily=False):
        """The Result, or a GatewayError. `fallback_from` names the provider whose daily limit
        sent the call here (logged on every row); with `quiet_daily`, a daily-limited pace isn't
        logged, as the fallback's row says why it answered."""
        user, task = self.user, self.task
        limit = routing.max_tokens(task, self.max_tokens, provider)
        tools = self.payload["tools"]
        request = providers.ProviderRequest(
            model=model,
            messages=self.payload["messages"],
            max_tokens=limit,
            tools=tools,
            json_output=self.json_output,
            reasoning_effort=routing.reasoning_effort(provider, model, self.reasoning),
            session_id=session_id(provider, credential, task),
        )

        def log(status, **fields):
            return _log(user, provider, model, task, status, fallback_from=fallback_from, **fields)

        try:
            _pace(user, provider, model, self.estimate, limit, self.deadline, self.waits)
        except _Paced as paced:
            error = RateLimited(provider, _resets_at(paced.wait), paced.reason)
            if not (quiet_daily and is_daily(error)):
                log(CallStatus.RATE_LIMITED, error="paced")
            raise error from None
        started = _clock()
        sent = _dump(self.payload)

        def failed(status, code):
            latency = int((_clock() - started) * 1000)
            _record_usage(user, 0, 0)
            return log(status, error=code, payload=sent, latency_ms=latency)

        try:
            reply = _send(user, provider, credential, request, self.deadline, self.waits)
        except providers.RateLimited as error:
            failed(CallStatus.RATE_LIMITED, "rate_limited")
            wait, bucket = ratelimits.wait_for(user, provider, model, self.estimate, limit)
            if not wait and error.retry_after:
                wait = error.retry_after
            raise RateLimited(provider, _resets_at(wait), wait_reason(provider, bucket)) from None
        except providers.KeyRejected as error:
            failed(CallStatus.ERROR, error.code)
            services.mark_invalid(credential)
            raise KeyRejected(
                f"{Provider(provider).label} refused your key. Replace it in AI settings."
            ) from None
        except providers.ProviderError as error:
            failed(CallStatus.ERROR, error.code)
            raise ProviderFailed from None

        latency = int((_clock() - started) * 1000)
        _record_usage(user, reply.tokens_in, reply.tokens_out)
        received = _dump(
            {
                "text": reply.text,
                "tool_calls": [
                    {"name": c.name, "arguments": c.arguments} for c in reply.tool_calls
                ],
            }
        )
        row = log(
            CallStatus.OK,
            payload=sent,
            response=received,
            tokens_in=reply.tokens_in,
            tokens_out=reply.tokens_out,
            latency_ms=latency,
        )
        cut_off = reply.finish_reason in providers.CUT_OFF
        try:
            tool_calls = _parse_tool_calls(reply.tool_calls, tools)
            wants_json = self.json_output and not tool_calls
            data = _parse_json(reply.text, self.response_schema) if wants_json else None
        except InvalidOutput:
            row.status = CallStatus.ERROR
            row.error = "cut_off" if cut_off else "invalid_output"
            row.save(update_fields=["status", "error", "updated_at"])
            if cut_off:
                raise CutOff from None
            raise
        return Result(
            text=reply.text,
            provider=provider,
            model=model,
            tokens_in=reply.tokens_in,
            tokens_out=reply.tokens_out,
            log_id=row.pk,
            tool_calls=tool_calls,
            data=data,
            fallback_from=fallback_from,
            cut_off=cut_off,
        )
