"""Unit tests for the redaction scanner. Every number below is a published test value or made
up; none is a real person's."""

import json
from decimal import Decimal

import pytest

from apps.ai import scanner
from apps.ai.scanner import (
    API_KEY,
    CARD_NUMBER,
    EMAIL,
    LONG_DIGITS,
    PHONE,
    POSTAL_CODE,
    SIN,
    TOKEN_PLAID,
    TRANSIT_INSTITUTION,
    kinds,
    luhn_valid,
    redact_payload,
    redact_text,
    scan,
    scan_text,
)


def kinds_in(text):
    return [f.kind for f in scan_text(text)]


# --- Luhn ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "digits", ["4111111111111111", "5555555555554444", "378282246310005", "130692544", "0"]
)
def test_luhn_valid(digits):
    assert luhn_valid(digits)


@pytest.mark.parametrize("digits", ["4111111111111112", "130692545", "1234567890"])
def test_luhn_invalid(digits):
    assert not luhn_valid(digits)


# --- Card numbers -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "4111111111111111",
        "Paid with 4111 1111 1111 1111 today",
        "card 5555-5555-5555-4444",
        "AMEX 3782 822463 10005",
        "Visa 4012888888881881.",
        "Oct 24 2026 4111 1111 1111 1111",
    ],
)
def test_card_numbers_found(text):
    assert CARD_NUMBER in kinds_in(text)


def test_card_number_failing_luhn_is_still_a_long_digit_string():
    assert kinds_in("4111111111111112") == [LONG_DIGITS]
    assert kinds_in("4111 1111 1111 1112") == [LONG_DIGITS]


def test_card_span_covers_only_the_card():
    text = "on Oct 24 2026 4111 1111 1111 1111 at a store"
    (finding,) = [f for f in scan_text(text) if f.kind == CARD_NUMBER]
    assert text[finding.start : finding.end] == "4111 1111 1111 1111"


# --- Long digit strings -------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "acct 1234567",
        "ref 98765432109",
        "PAYMENT 12-3456-7890",
        "account number 123456789012.",
        "id 1234 5678 9012",
    ],
)
def test_long_digit_strings_found(text):
    assert kinds_in(text)


def test_seven_contiguous_digits_is_the_threshold():
    assert kinds_in("x 123456 y") == []
    assert kinds_in("x 1234567 y") == [LONG_DIGITS]


# --- Transit and institution numbers ------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "transit 12345-001",
        "001-12345",
        "EFT 000112345",
        "Transit: 12345",
        "institution number 001",
        "Inst #010",
        "branch no. 00011",
        "routing 021000021",
    ],
)
def test_transit_and_institution_found(text):
    assert TRANSIT_INSTITUTION in kinds_in(text)


# --- Postal codes -------------------------------------------------------------------------


@pytest.mark.parametrize("text", ["K1A 0B1", "Toronto ON M5V3L9", "m5v 3l9", "NY 10001-1234"])
def test_postal_codes_found(text):
    assert POSTAL_CODE in kinds_in(text)


def test_postal_code_needs_valid_letters():
    # D, F, I, O, Q and U are never used in Canadian postal codes.
    assert kinds_in("D1A 0B1") == []
    assert kinds_in("K1A 0O1") == []


# --- Emails and phones --------------------------------------------------------------------


@pytest.mark.parametrize(
    "text", ["jane.example@example.com", "Contact: j_doe+bank@mail.example.ca.", "a1234567@x.io"]
)
def test_emails_found(text):
    assert kinds_in(text) == [EMAIL]


@pytest.mark.parametrize(
    "text",
    [
        "416-555-0199",
        "(416) 555-0199",
        "call 1-800-555-0199",
        "416.555.0199",
        "+1 416 555 0199",
        "+44 20 7946 0958",
        "555-0199",
    ],
)
def test_phones_found(text):
    assert kinds_in(text) == [PHONE]


# --- SIN ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text", ["130692544", "my number is 130 692 544", "130-692-544", "SIN 046 454 286"]
)
def test_sin_found(text):
    assert kinds_in(text) == [SIN]


def test_labelled_sin_found_even_if_luhn_fails():
    assert kinds_in("Social insurance number: 123 456 789") == [SIN]


def test_nine_digits_failing_luhn_is_a_long_digit_string():
    assert kinds_in("130692545") == [LONG_DIGITS]


# --- Plaid tokens and API keys ------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "access-sandbox-de3ce8ef-33f8-452c-a685-8671031fc0f6",
        "public-production-12345678-1234-1234-1234-123456789012",
        "link-development-aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
    ],
)
def test_plaid_tokens_found(text):
    assert kinds_in(text) == [TOKEN_PLAID]


@pytest.mark.parametrize(
    "text",
    [
        "gsk_" + "A1b2C3d4" * 6,
        "sk-ant-api03-" + "x9Y8z7W6" * 5,
        "sk-proj-" + "Ab1Cd2Ef3Gh4Ij5Kl6" * 2,
        "AKIAIOSFODNN7EXAMPLE",
        "Authorization: Bearer abcdefghijklmnop123456",
        "5f2b9c1d7e3a4f6b8c0d1e2f",  # a Plaid client_id shape (24 hex)
        "0a1b2c3d4e5f60718293a4b5c6d7e8",  # a Plaid secret shape (30 hex)
        "BxBXxLj1m4HMXBm9WZZmCWVbPjX16EHwv99vp",  # a Plaid account_id shape
        "x5Kq8vN2mR7tY1wZ4bC6dF9gH3jL0pS_aE-uI8oT2yQ=",  # a Fernet key shape
    ],
)
def test_api_keys_and_secrets_found(text):
    assert kinds_in(text) == [API_KEY]


# --- What prompts legitimately carry passes -----------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "2026-10-24",
        "2026-10-24T13:45:00Z",
        "24-10-2026",
        "Pizza Nova",
        "E-transfer (sent)",
        "1234567.89",
        "$1,234,567.89",
        "-45.20",
        "12345",
        "Dining: $180 of $250 this week",
        "de3ce8ef-33f8-452c-a685-8671031fc0f6",
        "/insights/api/spending-over-time/",
        "Groceries spending went from 412.50 to 389.10 between 2026-09-01 and 2026-09-30",
        "Rent 2026-10-01 -1850.00",
        "AMZN Mktp CA",
        "TFSA room 2026: 7000",
    ],
)
def test_prompt_content_passes(text):
    assert scan_text(text) == []


def test_typical_categorization_batch_passes():
    batch = {
        "rows": [
            {"i": 0, "date": "2026-10-20", "merchant": "Pizza Nova", "amount": Decimal("-23.45")},
            {"i": 1, "date": "2026-10-21", "merchant": "Rent", "amount": Decimal("-1850.00")},
            {"i": 2, "date": "2026-10-22", "merchant": "Payroll", "amount": Decimal("3210.77")},
        ],
        "categories": ["Dining", "Groceries", "Rent", "Transit"],
    }
    assert scan(batch) == []


# --- Payloads, findings and redaction ----------------------------------------------------


def test_scan_walks_nested_messages_and_reports_paths():
    messages = [
        {"role": "system", "content": "You categorize transactions."},
        {"role": "user", "content": "My card is 4111111111111111"},
    ]
    (finding,) = scan(messages)
    assert finding.kind == CARD_NUMBER
    assert finding.path == (1, "content")
    assert finding.label == "card number"


def test_scan_checks_dict_keys_and_numbers():
    assert kinds({"jane@example.com": 12}) == [EMAIL]
    assert kinds({"total": 12345678}) == [LONG_DIGITS]
    assert scan({"ok": True, "none": None, "n": 3}) == []


def test_findings_never_hold_the_matched_text():
    secret = "4111111111111111"
    (finding,) = scan_text(f"card {secret}")
    assert secret not in repr(finding)
    assert set(vars(finding)) == {"kind", "start", "end", "path"}


def test_kinds_are_in_priority_order_and_unique():
    text = "416-555-0199 jane@example.com 4111111111111111 416-555-0100"
    assert kinds(text) == [EMAIL, CARD_NUMBER, PHONE]


def test_email_wins_over_digits_inside_it():
    assert kinds_in("a4111111111111111@example.com") == [EMAIL]


def test_redact_text_replaces_each_match():
    text = "Card 4111 1111 1111 1111, email jane@example.com, phone 416-555-0199, total 12.50"
    assert redact_text(text) == (
        "Card [REDACTED:card_number], email [REDACTED:email], phone [REDACTED:phone], total 12.50"
    )


def test_redact_payload_keeps_shape_and_scans_clean():
    payload = {
        "messages": [
            {"role": "user", "content": "SIN 130 692 544 and K1A 0B1"},
            {"role": "user", "content": "access-sandbox-de3ce8ef-33f8-452c-a685-8671031fc0f6"},
        ],
        "max": 512,
        "acct": 1234567,
        "amount": Decimal("12.50"),
        "flag": False,
    }
    redacted = redact_payload(payload)
    assert redacted["messages"][0]["content"] == ("[REDACTED:sin] and [REDACTED:postal_code]")
    assert redacted["messages"][1]["content"] == "[REDACTED:plaid_token]"
    assert redacted["max"] == 512
    assert redacted["acct"] == "[REDACTED:long_digit_string]"
    assert redacted["amount"] == Decimal("12.50")
    assert redacted["flag"] is False
    assert scan(redacted) == []
    assert "130 692 544" not in json.dumps(redacted, default=str)


def test_every_kind_has_a_label_and_a_priority():
    assert set(scanner.LABELS) == set(scanner.PRIORITY) == set(scanner.DETECTORS)


def test_empty_input():
    assert scan_text("") == []
    assert scan("") == []
    assert redact_text("") == ""


def test_long_runs_of_numbers_scan_quickly():
    import time

    text = " ".join(str(n) for n in range(5000))
    started = time.monotonic()
    scan_text(text)
    assert time.monotonic() - started < 2
