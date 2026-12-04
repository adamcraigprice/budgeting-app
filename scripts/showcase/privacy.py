"""The capture script's privacy check: a screenshot is saved only when its page shows no dev key,
no email but the demo user's and no run of 7+ digits that could be an account, card, transit or
institution number. Pure functions, so tests can feed them text without a browser. A finding
names what leaked (a variable's name, never its value)."""

import re
from dataclasses import dataclass

DEMO_EMAIL = "demo@example.com"

# The dev-only keys the capture runs with (seed_dev_credentials), plus Django's own secrets.
# PLAID_ENV is left out: its value ("sandbox") is a word the Bank connections page shows.
SECRET_VARIABLES = (
    "GROQ_API_KEY",
    "CLOUDFLARE_API_TOKEN",
    "CLOUDFLARE_ACCOUNT_ID",
    "ANTHROPIC_API_KEY",
    "PLAID_CLIENT_ID",
    "PLAID_SECRET",
    "DJANGO_SECRET_KEY",
    "FIELD_ENCRYPTION_KEY",
    "BLIND_INDEX_KEY",
    "CRON_SECRET",
)
# Shorter values are too likely to match ordinary text; no real key is this short.
MIN_SECRET_LENGTH = 12
# A leak is the full value or any slice this long (a key cut off by the layout still leaks).
SLICE_LENGTH = 10

# Not after "//": `https://<key>@host` is a URL's user part (Plaid Link's error-reporting DSN),
# not someone's email.
EMAIL = re.compile(r"(?<![/A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
LONG_DIGITS = re.compile(r"(?<!\d)\d{7,}(?!\d)")


@dataclass(frozen=True)
class Finding:
    kind: str  # "secret", "email" or "digits"
    detail: str  # safe to print: a variable name, an email or a masked digit run

    def __str__(self):
        return f"{self.kind}: {self.detail}"


def secrets_from(environ):
    """{variable name: value} for each set secret variable long enough to check."""
    return {
        name: environ[name]
        for name in SECRET_VARIABLES
        if len(environ.get(name, "").strip()) >= MIN_SECRET_LENGTH
    }


def _slices(value):
    value = value.strip()
    if len(value) <= SLICE_LENGTH:
        return {value}
    return {value[i : i + SLICE_LENGTH] for i in range(len(value) - SLICE_LENGTH + 1)}


def secret_findings(text, secrets):
    return [
        Finding("secret", f"the value of {name}")
        for name, value in sorted(secrets.items())
        if any(piece in text for piece in _slices(value))
    ]


def email_findings(text, allowed=(DEMO_EMAIL,)):
    allowed = {email.lower() for email in allowed}
    found = sorted({match.lower() for match in EMAIL.findall(text)} - allowed)
    return [Finding("email", email) for email in found]


def mask(digits):
    return f"{digits[:2]}{'•' * (len(digits) - 4)}{digits[-2:]}"


def digit_findings(text):
    found = sorted(set(LONG_DIGITS.findall(text)))
    return [Finding("digits", f"{mask(run)} ({len(run)} digits)") for run in found]


def check_page(text, html, secrets):
    """Findings for one capture. The visible text is checked for keys, emails and long digit
    runs; the HTML behind it for keys and emails only (CSRF tokens and element IDs in markup
    hold digit runs that never show)."""
    findings = secret_findings(text, secrets) + email_findings(text) + digit_findings(text)
    seen = set(findings)
    for finding in secret_findings(html, secrets) + email_findings(html):
        if finding not in seen:
            seen.add(finding)
            findings.append(Finding(finding.kind, f"{finding.detail} (in the HTML)"))
    return findings
