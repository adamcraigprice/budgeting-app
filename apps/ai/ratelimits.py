"""Pacing against each provider's live rate limits (decisions.md, "AI rate limits: pacing").

Providers say how much of their limits is left on every response, 429s included:
- Groq, Cloudflare and other OpenAI-compatible APIs: `x-ratelimit-{limit,remaining,reset}-
  {requests,tokens}`, resets as durations ("1m26.4s", "3.03s", "500ms"). On Groq, requests are
  per day and tokens per minute, and a call is charged its prompt plus its whole `max_tokens`
  up front (checked live: 104 prompt tokens with max_tokens 300 took 404 off the 8,000).
- Anthropic: `anthropic-ratelimit-{requests,tokens,input-tokens,output-tokens}-{limit,remaining,
  reset}`, resets as RFC 3339 timestamps.
- Any 429: `retry-after` in seconds.
Header names were checked against a live Groq response; the providers' docs weren't reachable
from the build session, so Anthropic's names follow its documented scheme and anything missing
or malformed is ignored rather than trusted.

`remember` keeps what the latest response said per user, provider and model in the cache
(LocMemCache in development, DatabaseCache in production), and `wait_seconds` says how long a
call that needs so many tokens should wait before it's sent. Buckets refill evenly until their
reset time (a token bucket), so a call that needs a few hundred tokens waits seconds, not the
whole minute."""

import hashlib
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime

from django.core.cache import cache

REQUESTS = "requests"
TOKENS = "tokens"
INPUT_TOKENS = "input_tokens"
OUTPUT_TOKENS = "output_tokens"
KINDS = (REQUESTS, TOKENS, INPUT_TOKENS, OUTPUT_TOKENS)

# Nothing is remembered for longer than a day, whatever a header says.
MAX_MEMORY = 24 * 3600

_clock = time.time

DURATION = re.compile(r"(\d+(?:\.\d+)?)(ms|h|m|s)")
UNITS = {"h": 3600.0, "m": 60.0, "s": 1.0, "ms": 0.001}


@dataclass
class Bucket:
    kind: str
    remaining: float
    reset_at: float  # epoch seconds when the bucket is full again
    limit: float | None = None


@dataclass
class Limits:
    observed_at: float
    buckets: list = field(default_factory=list)
    retry_at: float | None = None  # epoch seconds a 429's retry-after points to

    def is_empty(self):
        return not self.buckets and self.retry_at is None


def parse_duration(value):
    """Seconds in "1m26.4s", "3.03s", "500ms", "2h0m0s" or a bare number, else None."""
    value = (value or "").strip()
    if not value:
        return None
    try:
        seconds = float(value)
        return seconds if seconds >= 0 else None
    except ValueError:
        pass
    parts = DURATION.findall(value)
    if not parts or "".join(n + u for n, u in parts) != value:
        return None
    return sum(float(number) * UNITS[unit] for number, unit in parts)


def _parse_reset(value, now):
    """A reset header as epoch seconds: a duration from now or an RFC 3339 timestamp."""
    seconds = parse_duration(value)
    if seconds is not None:
        return now + seconds
    try:
        moment = datetime.fromisoformat((value or "").strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        return None
    return max(now, moment.timestamp())


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def _header(headers, name):
    try:
        return headers.get(name)
    except AttributeError:
        return None


def parse_headers(headers, now=None):
    """The `Limits` a response's headers describe (empty when it said nothing usable)."""
    now = _clock() if now is None else now
    limits = Limits(observed_at=now)
    if not headers:
        return limits
    names = [
        (REQUESTS, "x-ratelimit-{}-requests"),
        (TOKENS, "x-ratelimit-{}-tokens"),
        (REQUESTS, "anthropic-ratelimit-requests-{}"),
        (TOKENS, "anthropic-ratelimit-tokens-{}"),
        (INPUT_TOKENS, "anthropic-ratelimit-input-tokens-{}"),
        (OUTPUT_TOKENS, "anthropic-ratelimit-output-tokens-{}"),
    ]
    for kind, pattern in names:
        remaining = _number(_header(headers, pattern.format("remaining")))
        reset_at = _parse_reset(_header(headers, pattern.format("reset")), now)
        if remaining is None or reset_at is None:
            continue
        limit = _number(_header(headers, pattern.format("limit")))
        limits.buckets.append(Bucket(kind, remaining, reset_at, limit))
    retry_after = parse_duration(_header(headers, "retry-after"))
    if retry_after is not None:
        limits.retry_at = now + retry_after
    return limits


def _key(user, provider, model):
    digest = hashlib.sha256(model.encode()).hexdigest()[:16]
    return f"ai-ratelimit:{user.pk}:{provider}:{digest}"


def remember(user, provider, model, limits):
    """Keeps the latest limits for this user, provider and model until they've all reset."""
    if limits is None or limits.is_empty():
        return
    now = _clock()
    ends = [bucket.reset_at for bucket in limits.buckets] + [limits.retry_at or now]
    timeout = int(min(MAX_MEMORY, max(ends) - now)) + 5
    data = asdict(limits)
    cache.set(_key(user, provider, model), data, timeout)


def recall(user, provider, model):
    data = cache.get(_key(user, provider, model))
    if not data:
        return None
    return Limits(
        observed_at=data["observed_at"],
        buckets=[Bucket(**bucket) for bucket in data["buckets"]],
        retry_at=data["retry_at"],
    )


def _ready_at(bucket, need, observed_at):
    """Epoch seconds when the bucket holds `need`, assuming it refills evenly until reset."""
    if bucket.remaining >= need:
        return observed_at
    full = bucket.limit
    if full is None or full <= bucket.remaining or bucket.reset_at <= observed_at:
        return bucket.reset_at
    need = min(need, full)
    rate = (full - bucket.remaining) / (bucket.reset_at - observed_at)
    return min(bucket.reset_at, observed_at + (need - bucket.remaining) / rate)


def wait_seconds(user, provider, model, input_tokens, output_tokens):
    """How long to wait before sending a call of about `input_tokens` in and up to
    `output_tokens` out, by what the provider last said (0 when it said nothing)."""
    return wait_for(user, provider, model, input_tokens, output_tokens)[0]


def wait_for(user, provider, model, input_tokens, output_tokens):
    """(seconds to wait, the Bucket that waits longest or None) for such a call: the bucket
    says why ("8,000 tokens"); None when only a 429's retry-after, or nothing, holds it."""
    limits = recall(user, provider, model)
    if limits is None:
        return 0.0, None
    needs = {
        REQUESTS: 1,
        TOKENS: input_tokens + output_tokens,
        INPUT_TOKENS: input_tokens,
        OUTPUT_TOKENS: output_tokens,
    }
    ready, holding = limits.retry_at or 0.0, None
    for bucket in limits.buckets:
        at = _ready_at(bucket, needs[bucket.kind], limits.observed_at)
        if at > ready:
            ready, holding = at, bucket
    wait = max(0.0, ready - _clock())
    return wait, (holding if wait > 0 else None)
