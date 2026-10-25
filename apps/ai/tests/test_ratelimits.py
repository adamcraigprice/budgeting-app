"""Pacing against the providers' live rate limits: reading their headers, remembering them per
user, provider and model, and how long a call waits (or why it isn't sent)."""

import pytest

from apps.ai import ratelimits

NOW = 1_800_000_000.0

GROQ_HEADERS = {
    # As a live Groq response sent them: requests per day, tokens per minute.
    "x-ratelimit-limit-requests": "1000",
    "x-ratelimit-limit-tokens": "8000",
    "x-ratelimit-remaining-requests": "999",
    "x-ratelimit-remaining-tokens": "7596",
    "x-ratelimit-reset-requests": "1m26.4s",
    "x-ratelimit-reset-tokens": "3.03s",
}
ANTHROPIC_HEADERS = {
    "anthropic-ratelimit-requests-limit": "50",
    "anthropic-ratelimit-requests-remaining": "49",
    "anthropic-ratelimit-requests-reset": "2027-01-15T08:00:01Z",
    "anthropic-ratelimit-input-tokens-limit": "50000",
    "anthropic-ratelimit-input-tokens-remaining": "100",
    "anthropic-ratelimit-input-tokens-reset": "2027-01-15T08:00:30Z",
    "anthropic-ratelimit-output-tokens-limit": "10000",
    "anthropic-ratelimit-output-tokens-remaining": "9000",
    "anthropic-ratelimit-output-tokens-reset": "2027-01-15T08:00:06Z",
}


@pytest.fixture
def clock(monkeypatch):
    now = {"t": NOW}
    monkeypatch.setattr(ratelimits, "_clock", lambda: now["t"])
    return now


@pytest.mark.parametrize(
    ("value", "seconds"),
    [
        ("3.03s", 3.03),
        ("1m26.4s", 86.4),
        ("500ms", 0.5),
        ("2h0m0s", 7200),
        ("6m0s", 360),
        ("7", 7),
        ("", None),
        ("soon", None),
        ("1m soon", None),
        ("-3", None),
        (None, None),
    ],
)
def test_durations(value, seconds):
    parsed = ratelimits.parse_duration(value)
    assert parsed == pytest.approx(seconds) if seconds is not None else parsed is None


def test_groq_headers():
    limits = ratelimits.parse_headers(GROQ_HEADERS, now=NOW)
    requests, tokens = limits.buckets
    assert (requests.kind, requests.remaining, requests.limit) == ("requests", 999, 1000)
    assert requests.reset_at == pytest.approx(NOW + 86.4)
    assert (tokens.kind, tokens.remaining, tokens.limit) == ("tokens", 7596, 8000)
    assert tokens.reset_at == pytest.approx(NOW + 3.03)
    assert limits.retry_at is None


def test_anthropic_headers_with_rfc3339_resets():
    from datetime import datetime

    now = datetime.fromisoformat("2027-01-15T08:00:00+00:00").timestamp()
    limits = ratelimits.parse_headers(ANTHROPIC_HEADERS, now=now)
    kinds = {bucket.kind: bucket for bucket in limits.buckets}
    assert set(kinds) == {"requests", "input_tokens", "output_tokens"}
    assert kinds["input_tokens"].reset_at == pytest.approx(now + 30)


def test_retry_after_and_junk():
    limits = ratelimits.parse_headers(
        {
            "retry-after": "12",
            "x-ratelimit-remaining-tokens": "lots",
            "x-ratelimit-reset-tokens": "1s",
            "x-ratelimit-remaining-requests": "5",
            "x-ratelimit-reset-requests": "whenever",
        },
        now=NOW,
    )
    assert limits.buckets == [] and limits.retry_at == NOW + 12
    assert ratelimits.parse_headers(None).is_empty()
    assert ratelimits.parse_headers({}).is_empty()


def remember(user, headers, model="openai/gpt-oss-20b"):
    ratelimits.remember(user, "groq", model, ratelimits.parse_headers(headers))


def test_nothing_remembered_means_no_wait(alice, clock):
    assert ratelimits.wait_seconds(alice, "groq", "openai/gpt-oss-20b", 900, 1200) == 0


def test_enough_tokens_left_means_no_wait(alice, clock):
    remember(alice, GROQ_HEADERS)
    assert ratelimits.wait_seconds(alice, "groq", "openai/gpt-oss-20b", 900, 1200) == 0


def test_too_few_tokens_waits_for_just_enough_to_refill(alice, clock):
    # 1,000 of 8,000 left, full again in 52.5s: 7,000 tokens refill at ~133 a second, so a
    # 2,100-token call waits for 1,100 of them (about 8.25s), not the whole 52.5s.
    remember(
        alice,
        {
            **GROQ_HEADERS,
            "x-ratelimit-remaining-tokens": "1000",
            "x-ratelimit-reset-tokens": "52.5s",
        },
    )
    wait = ratelimits.wait_seconds(alice, "groq", "openai/gpt-oss-20b", 900, 1200)
    assert wait == pytest.approx(8.25)
    clock["t"] += 5
    assert ratelimits.wait_seconds(alice, "groq", "openai/gpt-oss-20b", 900, 1200) == pytest.approx(
        3.25
    )
    clock["t"] += 10
    assert ratelimits.wait_seconds(alice, "groq", "openai/gpt-oss-20b", 900, 1200) == 0


def test_without_a_limit_header_it_waits_for_the_reset(alice, clock):
    headers = {"x-ratelimit-remaining-tokens": "100", "x-ratelimit-reset-tokens": "40s"}
    remember(alice, headers)
    assert ratelimits.wait_seconds(alice, "groq", "openai/gpt-oss-20b", 50, 100) == pytest.approx(
        40
    )


def test_no_requests_left_waits_for_one_to_refill(alice, clock):
    # Groq refills requests evenly too: one used of 1,000 a day showed a reset of 1m26.4s
    # (86,400s / 1,000). All 1,000 used with 2 hours to full means one is back in 7.2s.
    remember(
        alice,
        {
            **GROQ_HEADERS,
            "x-ratelimit-remaining-requests": "0",
            "x-ratelimit-reset-requests": "2h0m0s",
        },
    )
    wait = ratelimits.wait_seconds(alice, "groq", "openai/gpt-oss-20b", 10, 10)
    assert wait == pytest.approx(7.2)


def test_retry_after_is_honoured(alice, clock):
    remember(alice, {"retry-after": "20"})
    assert ratelimits.wait_seconds(alice, "groq", "openai/gpt-oss-20b", 10, 10) == pytest.approx(20)


def test_a_call_bigger_than_the_whole_limit_waits_for_a_full_bucket(alice, clock):
    remember(
        alice,
        {**GROQ_HEADERS, "x-ratelimit-remaining-tokens": "0", "x-ratelimit-reset-tokens": "60s"},
    )
    assert ratelimits.wait_seconds(
        alice, "groq", "openai/gpt-oss-20b", 9000, 4000
    ) == pytest.approx(60)


def test_anthropic_input_and_output_buckets_are_checked_separately(alice, clock):
    from datetime import datetime

    clock["t"] = datetime.fromisoformat("2027-01-15T08:00:00+00:00").timestamp()
    ratelimits.remember(
        alice, "anthropic", "claude-haiku-5-5", ratelimits.parse_headers(ANTHROPIC_HEADERS)
    )
    # Plenty of output tokens, but only 100 input tokens of 50,000 left until 30s from now.
    assert ratelimits.wait_seconds(alice, "anthropic", "claude-haiku-5-5", 50, 4000) == 0
    wait = ratelimits.wait_seconds(alice, "anthropic", "claude-haiku-5-5", 1000, 100)
    assert 0 < wait < 1


def test_limits_are_per_user_provider_and_model(alice, bob, clock):
    remember(alice, {"retry-after": "20"})
    assert ratelimits.wait_seconds(bob, "groq", "openai/gpt-oss-20b", 10, 10) == 0
    assert ratelimits.wait_seconds(alice, "groq", "openai/gpt-oss-120b", 10, 10) == 0
    assert ratelimits.wait_seconds(alice, "cloudflare", "openai/gpt-oss-20b", 10, 10) == 0


def test_an_empty_response_leaves_what_was_remembered(alice, clock):
    remember(alice, {"retry-after": "20"})
    remember(alice, {})
    assert ratelimits.wait_seconds(alice, "groq", "openai/gpt-oss-20b", 10, 10) == pytest.approx(20)


def test_wait_for_names_the_bucket_that_holds_the_call(alice, clock):
    model = "openai/gpt-oss-20b"
    assert ratelimits.wait_for(alice, "groq", model, 10, 10) == (0.0, None)
    remember(alice, GROQ_HEADERS)
    assert ratelimits.wait_for(alice, "groq", model, 900, 1200) == (0.0, None)
    remember(
        alice,
        {**GROQ_HEADERS, "x-ratelimit-remaining-tokens": "0", "x-ratelimit-reset-tokens": "60s"},
    )
    wait, bucket = ratelimits.wait_for(alice, "groq", model, 900, 1200)
    assert wait > 0 and (bucket.kind, bucket.limit) == ("tokens", 8000)
    # Only a 429's retry-after: no bucket to name.
    remember(alice, {"retry-after": "20"})
    assert ratelimits.wait_for(alice, "groq", model, 10, 10) == (pytest.approx(20), None)
