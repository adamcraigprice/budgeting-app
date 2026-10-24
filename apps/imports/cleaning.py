"""Identifier stripping and merchant cleanup for imported and synced rows. Runs before anything
is saved, so full account, card, transit and institution numbers never reach the database.

Cleanup v2 also drops reference numbers, bill-payment account numbers, phone numbers and long
digit strings from merchant names, and finds an e-transfer's counterparty so a user's label
("Rent") can match it by a blind index. Merchant names are what the AI sees, so they also lose
street addresses and anything the AI's redaction scanner would flag (postal codes, emails,
long opaque codes); the leak tests in tests/leak/ check that. `legacy_cleaning` keeps the
cleanup v1 rows were saved with, for `backfill_merchants`."""

import re

from apps.ai.scanner import scan_text
from apps.core.validators import ACCOUNT_NUMBER_SHAPE

# Card numbers in groups of four, or any run of five or more digits.
IDENTIFIER = re.compile(r"\d{4}(?:[ -]\d{4}){2,}|\d{5,}")
# Digits split into groups by single spaces or dashes ("12-3456", "416 555 0199").
DIGIT_GROUPS = re.compile(r"(?<![\w.])\d+(?:[ -]\d+)+(?![\w.])")
LONG_DIGIT_GROUP = 5  # digits in a group run that make it an identifier
DATE = re.compile(r"\d{4}-\d{1,2}-\d{1,2}|\d{1,2}-\d{1,2}-\d{4}")  # kept: not an identifier
# BMO's transaction codes: [DN] debit, [CW] withdrawal, [PR] purchase, ...
BANK_CODE = re.compile(r"\[[A-Z]{2}\]")
STORE_NUMBER = re.compile(r"#\s*\d*")
# CIBC chequing descriptions start with the channel and transaction type.
CIBC_PREFIX = re.compile(
    r"^(?:point of sale - (?:interac|visa debit) (?:retail purchase|refund)"
    r"|electronic funds transfer (?:preauthorized debit|pay|deposit)"
    r"|internet banking (?:internet bill pay|internet transfer)"
    r"|automated banking machine)\b",
    re.IGNORECASE,
)
# "BILL PAYMENT ROGERS": the payee is the merchant.
BILL_PAYMENT_PREFIX = re.compile(
    r"^(?:(?:online|internet|telephone|mobile)\s+)?(?:bill\s*payment|bill\s*pmt|bill\s*pay)\b"
    r"[\s,:-]*",
    re.IGNORECASE,
)
# A reference, confirmation or authorization code: the word and a code that has a digit.
REFERENCE = re.compile(
    r"\b(?:ref(?:erence)?|conf(?:irmation)?|auth(?:orization)?|trace|txn|trans(?:action)?"
    r"|inv(?:oice)?|order|receipt|rcpt)\b\.?\s*(?:no\.?|num(?:ber)?|id)?\s*[#:]?\s*"
    r"(?=[a-z0-9-]*\d)[a-z0-9-]+",
    re.IGNORECASE,
)
# The payee's account number on a bill payment: "ACCT 123456789", "A/C #XXXX1234".
ACCOUNT_REFERENCE = re.compile(
    r"\b(?:acct|account|acc|a/c)\b\.?\s*(?:no\.?|num(?:ber)?)?\s*[#:]?\s*"
    r"(?:(?=[\dx*-]*\d)[\dx*][\dx*-]*(?:\s\d[\d-]*)*|[x*]{3,})",
    re.IGNORECASE,
)
# What's left when the number was already stripped: a trailing "REF", "ACCT #" or "CONF:".
DANGLING_LABEL = re.compile(
    r"[\s,]*\b(?:acct|account|a/c|ref(?:erence)?|conf(?:irmation)?|auth|trace|txn)\b"
    r"\.?\s*(?:no\.?|num(?:ber)?)?\s*[#:]?\s*$",
    re.IGNORECASE,
)
# A masked card or account number: "******1234", "XXXX1234".
MASKED_NUMBER = re.compile(r"(?<!\w)(?:\*{2,}[\dx*]*|x{3,}\d{2,4}\b)", re.IGNORECASE)
# North American phone numbers: "416-555-0199", "(416) 555-0199", "1-800-555-0199", dots too.
PHONE = re.compile(
    r"(?<![\w.])(?:\+?1[\s.-]?)?(?:\(\d{3}\)\s?|\d{3}[\s.-])\d{3}[\s.-]\d{4}(?![\w.])"
)
# A street address: a civic number, one to three words and a street type ("88 LARKSPUR CRES").
STREET_ADDRESS = re.compile(
    r"\b\d{1,6}[a-z]?\s+(?:[a-z][\w'.-]*\s+){1,3}"
    r"(?:st|street|ave|avenue|rd|road|blvd|boulevard|dr|drive|cres|crescent|crt|ct|court"
    r"|lane|ln|pl|place|pkwy|parkway|hwy|highway|terr|terrace)\b\.?"
    r"(?:\s+(?:n|s|e|w|north|south|east|west)\b)?",
    re.IGNORECASE,
)
# Card processors' prefixes: Square, Toast, Shopify, PayPal, FastSpring.
PROCESSOR_PREFIX = re.compile(r"^(?:sq ?\*|tst[-*]|sp ?\*|paypal ?\*|pp ?\*|fs ?\*)\s*", re.I)
# Person-to-person payment processors: their merchant text can carry a person's handle
# ("PAYPAL *JQUINLAN"), so the AI sees only the processor's name (decisions.md, "Processor
# handles never reach the AI"). Checked against the bank text and the merchant name.
P2P_PROCESSORS = [
    (re.compile(r"\bpaypal\b|(?<![a-z])pp ?\*", re.I), "PayPal"),
    (re.compile(r"\bvenmo\b", re.I), "Venmo"),
    (re.compile(r"\bcash ?app\b|\bsquare ?cash\b|(?<![a-z])sq ?\*\s*cash\b", re.I), "Cash App"),
    (
        re.compile(
            r"\btransfer ?wise\b|^wise\b|\bwise\s*(?:\*|\b(?:inc|ltd|payments?|transfer)\b)",
            re.I,
        ),
        "Wise",
    ),
    (re.compile(r"\bzelle\b", re.I), "Zelle"),
    (re.compile(r"\bapple ?cash\b", re.I), "Apple Cash"),
    (re.compile(r"\brevolut\b", re.I), "Revolut"),
]
E_TRANSFER = re.compile(r"\be[\s-]?(?:transfer|trnsfr|tfr|trf)\b", re.IGNORECASE)
# Wealthsimple's transfers between people ("Received from Jane Example").
PERSON_TRANSFER = re.compile(r"^(?:received from|sent to)\s", re.IGNORECASE)

PROVINCES = "AB BC MB NB NL NS NT NU ON PE QC SK YT"
CITIES = [
    "Toronto", "North York", "Scarborough", "Etobicoke", "Mississauga", "Brampton", "Markham",
    "Vaughan", "Richmond Hill", "Oakville", "Burlington", "Hamilton", "Oshawa", "Ottawa",
    "Kingston", "Kitchener", "Waterloo", "Guelph", "London", "Windsor", "Montreal", "Montréal",
    "Laval", "Gatineau", "Quebec", "Québec", "Halifax", "Winnipeg", "Regina", "Saskatoon",
    "Calgary", "Edmonton", "Vancouver", "Burnaby", "Surrey", "Richmond", "Victoria",
]  # fmt: skip
# Short city codes card terminals print ("PIZZA NOVA 1234 TOR").
CITY_CODES = ["TOR", "MTL", "VAN", "OTT", "CGY", "EDM", "WPG", "HFX"]
# Where the store is, at the end: "TORONTO ON", "TORONTO, ON", "ON", "TOR", a short store
# number, or a marker like "(REFUND)" (the amount's sign already says so).
TRAILING_PLACE = re.compile(
    r"[\s,]+(?:"
    + "|".join([*PROVINCES.split(), *CITIES, *CITY_CODES])
    + r"|\d{1,4}|\(\w+\))[\s,.]*$",
    re.IGNORECASE,
)
# Kept in capitals when an all-caps name is put in title case.
ACRONYMS = {"ATM", "BMO", "CIBC", "RBC", "TD", "HSBC", "LCBO", "IGA", "KFC", "TTC", "GO", "CA"}

UNKNOWN_MERCHANT = "Unknown"

# Words around an e-transfer's counterparty that aren't part of the name. Based on fake
# fixture wording (BMO, CIBC, Wealthsimple, Plaid); tune against real statements.
COUNTERPARTY_FILLER = {
    "interac", "e", "transfer", "etransfer", "sent", "send", "received", "receive", "to", "from",
    "autodeposit", "auto", "deposit", "request", "requested", "fulfilled", "money", "payment",
    "email", "mobile", "online", "internet", "banking", "via", "by", "dr", "cr", "debit", "credit",
    "cancelled", "canceled", "reclaim", "reversal", "stop",
}  # fmt: skip
NAME_WORD = re.compile(r"[^\W\d_][\w'.-]*")


def collapse(text):
    return " ".join(text.split())


def strip_identifiers(text):
    """The text with long digit runs, card numbers and digit groups of 5+ digits (account
    numbers written "12-3456", phone numbers written "416 555 0199") removed."""
    while ACCOUNT_NUMBER_SHAPE.search(text):
        text = IDENTIFIER.sub(" ", text)
    return collapse(DIGIT_GROUPS.sub(_drop_long_group, text))


def _drop_long_group(match):
    group = match.group()
    digits = sum(char.isdigit() for char in group)
    if digits < LONG_DIGIT_GROUP or DATE.fullmatch(group):
        return group
    return " "


def strip_noise(text):
    """Reference numbers, payee account numbers, phone numbers and identifiers removed: for
    merchant names, never the stored bank text (dedupe compares that). Street addresses and
    whatever the redaction scanner still flags go too, so a postal code, email or long opaque
    code can't reach a prompt through a merchant name."""
    text = ACCOUNT_REFERENCE.sub(" ", text)
    text = REFERENCE.sub(" ", text)
    text = MASKED_NUMBER.sub(" ", text)
    text = PHONE.sub(" ", text)
    text = STREET_ADDRESS.sub(" ", drop_flagged(text))
    text = strip_identifiers(text)
    while True:
        shorter = DANGLING_LABEL.sub("", text)
        if shorter == text or not shorter.strip(" ,"):
            return text
        text = shorter


def drop_flagged(text):
    """The text without the spans the AI's redaction scanner would flag."""
    for finding in reversed(scan_text(text)):
        text = f"{text[: finding.start]} {text[finding.end :]}"
    return text


def is_e_transfer(description):
    return bool(E_TRANSFER.search(description))


def is_person_transfer(description):
    return is_e_transfer(description) or bool(PERSON_TRANSFER.search(description))


def person_transfer_merchant(description, amount):
    """ "E-transfer (sent)", "Transfer (received)" and so on, or None for other rows."""
    direction = "sent" if amount < 0 else "received"
    if is_e_transfer(description):
        return f"E-transfer ({direction})"
    if PERSON_TRANSFER.search(description):
        return f"Transfer ({direction})"
    return None


# The merchants a transfer between people gets; a label replaces only these.
PERSON_TRANSFER_MERCHANTS = frozenset(
    f"{kind} ({direction})"
    for kind in ("E-transfer", "Transfer")
    for direction in ("sent", "received")
)


def p2p_processor(*texts):
    """The person-to-person processor ("PayPal", "Venmo", ...) named in any of the texts (the
    bank text, the merchant name), or None."""
    for text in texts:
        text = CIBC_PREFIX.sub(" ", BANK_CODE.sub(" ", text or "")).strip()
        for pattern, name in P2P_PROCESSORS:
            if pattern.search(text):
                return name
    return None


def clean_merchant(description, amount):
    """A merchant name to show and match rules on: bank codes, processor prefixes, store
    numbers, reference and account numbers, phone numbers and the store's city and province
    removed, and an all-caps name in title case. E-transfers and transfers between people
    never carry the counterparty's name: it stays only in the encrypted raw description."""
    person = person_transfer_merchant(description, amount)
    if person:
        return person
    text = CIBC_PREFIX.sub(" ", BANK_CODE.sub(" ", description))
    # Account and reference numbers go before store numbers, so "ACCT # 12-3456" goes whole.
    text = STORE_NUMBER.sub(" ", strip_noise(text)).strip()
    text = BILL_PAYMENT_PREFIX.sub("", text) or text
    text = PROCESSOR_PREFIX.sub("", collapse(text))
    text = strip_place(text)
    if text == text.upper():
        text = title_case(text)
    return text[:100].strip(" *-,") or UNKNOWN_MERCHANT


def clean_name(name):
    """A merchant name someone else already cleaned (Plaid's): only the noise removed."""
    return collapse(strip_noise(name or ""))[:100].strip(" *-,")


def counterparty(description):
    """The person on the other side of an e-transfer or a transfer between people, normalised
    (casefolded, digits and filler words dropped), or "" when there's no name to find. Only a
    blind index of it is ever stored."""
    text = CIBC_PREFIX.sub(" ", BANK_CODE.sub(" ", description or "")).strip()
    person = PERSON_TRANSFER.search(text)
    if person:
        return _name_in(text[person.end() :])
    match = E_TRANSFER.search(text)
    if not match:
        return ""
    return _name_in(text[match.end() :]) or _name_in(text[: match.start()])


def _name_in(text):
    words = [word for word in NAME_WORD.findall(text) if not any(c.isdigit() for c in word)]
    words = [word.strip(".-'").casefold() for word in words]
    words = [word for word in words if word]
    while words and words[0] in COUNTERPARTY_FILLER:
        words.pop(0)
    while words and words[-1] in COUNTERPARTY_FILLER:
        words.pop()
    return " ".join(words)


def strip_place(text):
    """Drops trailing cities, provinces and store numbers, keeping at least one word."""
    while True:
        shorter = TRAILING_PLACE.sub("", text)
        if shorter == text or not shorter.strip(" ,"):
            return text.strip(" ,")
        text = shorter


def title_case(text):
    """ "TIM HORTONS" becomes "Tim Hortons" ("MCDONALD'S" becomes "Mcdonald's", not str.title's
    "Mcdonald'S"); known acronyms stay in capitals."""
    return " ".join(
        word if word in ACRONYMS else word[:1] + word[1:].lower() for word in text.split()
    )
