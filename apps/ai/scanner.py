"""The redaction scanner: finds banking identifiers, personal details and secrets in text bound
for an LLM. The gateway runs `scan()` on the whole outbound payload and blocks the call on any
finding; `redact_payload()` makes the copy that is logged for audit.

A finding carries only its kind, position and path, never the matched text, so a blocked call
can be logged with the pattern type alone (decisions.md, "Redaction scanner alerts").

The scanner is the second line of defence: identifier stripping and merchant cleanup
(`imports.cleaning`) run before anything is saved, and prompts are built only from cleaned
fields. It is tuned so the things prompts legitimately carry pass: ISO dates, decimal amounts
("1234567.89", "1,234.56"), short numbers and UUIDs.
"""

import re
from dataclasses import dataclass
from decimal import Decimal

CARD_NUMBER = "card_number"
SIN = "sin"
TRANSIT_INSTITUTION = "transit_institution"
POSTAL_CODE = "postal_code"
EMAIL = "email"
PHONE = "phone"
LONG_DIGITS = "long_digit_string"
TOKEN_PLAID = "plaid_token"
API_KEY = "api_key"

# What the AI activity page shows for each kind.
LABELS = {
    CARD_NUMBER: "card number",
    SIN: "social insurance number",
    TRANSIT_INSTITUTION: "transit or institution number",
    POSTAL_CODE: "postal code",
    EMAIL: "email address",
    PHONE: "phone number",
    LONG_DIGITS: "long digit string",
    TOKEN_PLAID: "Plaid token",
    API_KEY: "API key or secret",
}

# Overlapping matches keep the earlier kind here: an email beats the digits inside it, a card
# number beats the long digit string it also is.
PRIORITY = [
    TOKEN_PLAID, API_KEY, EMAIL, CARD_NUMBER, SIN, TRANSIT_INSTITUTION, POSTAL_CODE, PHONE,
    LONG_DIGITS,
]  # fmt: skip

LONG_DIGIT_MIN = 7  # Canadian account numbers are 7 to 12 digits
CARD_MIN, CARD_MAX = 13, 19

# Not part of a longer number, and not the integer part of a decimal amount.
_NUM_START = r"(?<![\w.])"
_NUM_END = r"(?![\w]|[.,]\d)"

TOKEN_RE_PLAID = re.compile(
    r"\b(?:access|public|link|processor|item|user)-(?:sandbox|development|production)-"
    r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b",
    re.IGNORECASE,
)
API_KEY_RE = re.compile(
    r"(?<![\w-])(?:"
    r"gsk_[A-Za-z0-9]{20,}"  # Groq
    r"|sk-ant-[A-Za-z0-9_-]{20,}"  # Anthropic
    r"|sk-(?:proj-)?[A-Za-z0-9_-]{20,}"  # OpenAI-style
    r"|gh[pousr]_[A-Za-z0-9]{30,}"  # GitHub
    r"|AKIA[0-9A-Z]{16}"  # AWS access key ID
    r"|xox[abprs]-[A-Za-z0-9-]{10,}"  # Slack
    r")"
    r"|\bBearer\s+[A-Za-z0-9._~+/-]{16,}=*",
)
# Any long opaque token with letters and digits (Plaid client_id/secret/ids, Cloudflare tokens,
# Fernet keys). Slashes are left out so URL paths don't match.
OPAQUE_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_+=-])[A-Za-z0-9_+-]{32,}={0,2}(?![A-Za-z0-9_+=-])")
HEX_TOKEN_RE = re.compile(r"\b[0-9a-fA-F]{24,}\b")
UUID_RE = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.IGNORECASE)

EMAIL_RE = re.compile(
    r"(?<![\w.+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b"
)

# Digits with single spaces or dashes between groups: candidates for card numbers.
DIGIT_RUN_RE = re.compile(_NUM_START + r"\d+(?:[ -]\d+)*" + _NUM_END)

SIN_RE = re.compile(_NUM_START + r"\d{3}([ -]?)\d{3}\1\d{3}" + _NUM_END)
SIN_LABELLED_RE = re.compile(
    r"\b(?:SIN|NAS|social\s+insurance(?:\s+(?:number|no\.?|#))?)\b\s*(?:no\.?|number|#)?"
    r"\s*[:#]?\s*\d{3}[ -]?\d{3}[ -]?\d{3}(?!\d)",
    re.IGNORECASE,
)

TRANSIT_RE = re.compile(
    r"(?<![\w.-])(?:\d{5}-\d{3}|\d{3}-\d{5})(?![\w-]|\.\d)"  # 12345-001, 001-12345
    r"|" + _NUM_START + r"0\d{8}" + _NUM_END  # EFT routing: 0 + institution + transit
)
TRANSIT_LABELLED_RE = re.compile(
    r"\b(?:transit|branch|institution|inst|routing|aba|swift|bic)\b\.?\s*"
    r"(?:no\.?|num(?:ber)?|code|#|id)?\s*[:#]?\s*\d{3,9}(?!\d)",
    re.IGNORECASE,
)

_FSA = "ABCEGHJKLMNPRSTVXY"
_LDU = "ABCEGHJKLMNPRSTVWXYZ"
POSTAL_RE = re.compile(
    rf"\b[{_FSA}]\d[{_LDU}][ -]?\d[{_LDU}]\d\b"  # Canada: K1A 0B1
    r"|(?<![\w.-])\d{5}-\d{4}(?![\w-])",  # US ZIP+4 (a bare 5-digit ZIP looks like an amount)
    re.IGNORECASE,
)

PHONE_RE = re.compile(
    # North American: 416-555-0199, (416) 555-0199, 1-800-555-0199, 416.555.0199
    r"(?<![\w.])(?:\+?1[\s.-]?)?(?:\(\d{3}\)\s?|\d{3}[\s.-])\d{3}[\s.-]\d{4}(?![\w]|\.\d)"
    r"|(?<![\w.-])\d{3}-\d{4}(?![\w-]|\.\d)"  # local: 555-0199
    r"|(?<![\w+])\+\d[\d\s().-]{6,}\d(?!\w)"  # international: +44 20 7946 0958
)

# Contiguous digits, or groups joined by dashes (dates excluded below).
LONG_DIGITS_RE = re.compile(_NUM_START + r"\d+(?:-\d+)*" + _NUM_END)
# Groups of three or more digits joined by single spaces: "1234 5678 9012".
SPACED_DIGITS_RE = re.compile(_NUM_START + r"\d{3,}(?: \d{3,})+" + _NUM_END)
SPACED_DIGIT_MIN = 12
DATE_GROUPS = {(4, 2, 2), (4, 1, 1), (4, 1, 2), (4, 2, 1), (2, 2, 4), (1, 2, 4), (2, 1, 4)}


@dataclass(frozen=True)
class Finding:
    """One match: its kind, where it is in the string, and which payload value held it.
    Deliberately holds no matched text."""

    kind: str
    start: int
    end: int
    path: tuple = ()

    @property
    def label(self):
        return LABELS[self.kind]


def luhn_valid(digits):
    """The Luhn checksum used by card numbers and SINs."""
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def _digits(s):
    return re.sub(r"\D", "", s)


def _has_letter_and_digit(s):
    return any(c.isdigit() for c in s) and any(c.isalpha() for c in s)


def _card_numbers(text):
    """Card numbers: 13-19 digits passing Luhn, contiguous or in groups. A run of groups is
    also checked window by window, so a card number next to other numbers is still found."""
    for m in DIGIT_RUN_RE.finditer(text):
        groups = [(g.start(), g.end()) for g in re.finditer(r"\d+", m.group())]
        if len(groups) == 1:
            if CARD_MIN <= m.end() - m.start() <= CARD_MAX and luhn_valid(m.group()):
                yield m.start(), m.end()
            continue
        for i in range(len(groups)):
            digits, longest = "", None
            for j in range(i, len(groups)):
                digits += m.group()[groups[j][0] : groups[j][1]]
                if len(digits) > CARD_MAX:
                    break
                if len(digits) >= CARD_MIN and luhn_valid(digits):
                    longest = j
            if longest is not None:
                yield m.start() + groups[i][0], m.start() + groups[longest][1]


def _sins(text):
    for m in SIN_RE.finditer(text):
        digits = _digits(m.group())
        if digits[0] not in "08" and luhn_valid(digits):
            yield m.start(), m.end()
    for m in SIN_LABELLED_RE.finditer(text):
        yield m.start(), m.end()


def _api_keys(text):
    for m in API_KEY_RE.finditer(text):
        yield m.start(), m.end()
    for m in OPAQUE_TOKEN_RE.finditer(text):
        token = m.group()
        if _has_letter_and_digit(token) and not UUID_RE.fullmatch(token):
            yield m.start(), m.end()
    for m in HEX_TOKEN_RE.finditer(text):
        if _has_letter_and_digit(m.group()):
            yield m.start(), m.end()


def _phones(text):
    for m in PHONE_RE.finditer(text):
        if m.group().startswith("+") and not 8 <= len(_digits(m.group())) <= 15:
            continue
        yield m.start(), m.end()


def _long_digits(text):
    for m in LONG_DIGITS_RE.finditer(text):
        groups = tuple(len(g) for g in m.group().split("-"))
        if len(groups) == 3 and groups in DATE_GROUPS:
            continue
        if sum(groups) >= LONG_DIGIT_MIN:
            yield m.start(), m.end()
    for m in SPACED_DIGITS_RE.finditer(text):
        if len(_digits(m.group())) >= SPACED_DIGIT_MIN:
            yield m.start(), m.end()


def _regex(pattern):
    def find(text):
        for m in pattern.finditer(text):
            yield m.start(), m.end()

    return find


DETECTORS = {
    TOKEN_PLAID: [_regex(TOKEN_RE_PLAID)],
    API_KEY: [_api_keys],
    EMAIL: [_regex(EMAIL_RE)],
    CARD_NUMBER: [_card_numbers],
    SIN: [_sins],
    TRANSIT_INSTITUTION: [_regex(TRANSIT_RE), _regex(TRANSIT_LABELLED_RE)],
    POSTAL_CODE: [_regex(POSTAL_RE)],
    PHONE: [_phones],
    LONG_DIGITS: [_long_digits],
}


def scan_text(text, path=()):
    """Every sensitive match in one string, in order, without overlaps."""
    if not text:
        return []
    accepted = []
    for kind in PRIORITY:
        spans = {span for detector in DETECTORS[kind] for span in detector(text)}
        # Longest first, so a labelled match ("SIN 046 454 286") wins over its bare part.
        for start, end in sorted(spans, key=lambda s: (s[0] - s[1], s[0])):
            if all(end <= f.start or start >= f.end for f in accepted):
                accepted.append(Finding(kind, start, end, path))
    return sorted(accepted, key=lambda f: f.start)


def _strings(payload, path=()):
    """(path, string) for every string in a payload of dicts, lists and scalars. Dict keys are
    scanned too: a key can be a merchant name."""
    if isinstance(payload, bool) or payload is None:
        return
    if isinstance(payload, str):
        yield path, payload
    elif isinstance(payload, (int, float, Decimal)):
        yield path, str(payload)
    elif isinstance(payload, dict):
        for key, value in payload.items():
            yield (*path, "<key>", key), str(key)
            yield from _strings(value, (*path, key))
    elif isinstance(payload, (list, tuple, set, frozenset)):
        for i, value in enumerate(payload):
            yield from _strings(value, (*path, i))
    else:
        yield path, str(payload)


def scan(payload):
    """Every finding in a payload (a string, or nested dicts/lists such as chat messages and
    tool definitions). An empty list means the payload is safe to send."""
    findings = []
    for path, text in _strings(payload):
        findings.extend(scan_text(text, path))
    return findings


def kinds(payload):
    """The pattern types found, in priority order: what a blocked call is logged with."""
    found = {f.kind for f in scan(payload)}
    return [kind for kind in PRIORITY if kind in found]


def redact_text(text):
    """The string with each match replaced by [REDACTED:<kind>]."""
    if not isinstance(text, str):
        return text
    out = text
    for f in reversed(scan_text(text)):
        out = f"{out[: f.start]}[REDACTED:{f.kind}]{out[f.end :]}"
    return out


def redact_payload(payload):
    """A copy of the payload with every string (and dict key) redacted; numbers that would be
    flagged become redacted strings. Safe to log."""
    if isinstance(payload, bool) or payload is None:
        return payload
    if isinstance(payload, str):
        return redact_text(payload)
    if isinstance(payload, (int, float, Decimal)):
        return payload if not scan_text(str(payload)) else redact_text(str(payload))
    if isinstance(payload, dict):
        return {redact_payload(k): redact_payload(v) for k, v in payload.items()}
    if isinstance(payload, (list, tuple)):
        return type(payload)(redact_payload(v) for v in payload)
    if isinstance(payload, (set, frozenset)):
        return type(payload)(redact_payload(v) for v in payload)
    return redact_text(str(payload))
