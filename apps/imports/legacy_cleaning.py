"""The merchant cleanup as it was before cleanup v2, frozen. `backfill_merchants` rewrites a
row only while its merchant still equals what this produced from its bank text, so a merchant
the user edited is left alone. Don't change it: it describes rows already saved."""

import re

from apps.core.validators import ACCOUNT_NUMBER_SHAPE

# Card numbers in groups of four, or any run of five or more digits.
IDENTIFIER = re.compile(r"\d{4}(?:[ -]\d{4}){2,}|\d{5,}")
# BMO's transaction codes: [DN] debit, [CW] withdrawal, [PR] purchase, ...
BANK_CODE = re.compile(r"\[[A-Z]{2}\]")
STORE_NUMBER = re.compile(r"#\s*\d+")
# CIBC chequing descriptions start with the channel and transaction type.
CIBC_PREFIX = re.compile(
    r"^(?:point of sale - (?:interac|visa debit) (?:retail purchase|refund)"
    r"|electronic funds transfer (?:preauthorized debit|pay|deposit)"
    r"|internet banking (?:internet bill pay|internet transfer)"
    r"|automated banking machine)\b",
    re.IGNORECASE,
)
# Card processors' prefixes: Square, Toast, Shopify, PayPal, FastSpring.
PROCESSOR_PREFIX = re.compile(r"^(?:sq ?\*|tst[-*]|sp ?\*|paypal ?\*|pp ?\*|fs ?\*)\s*", re.I)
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
# Where the store is, at the end: "TORONTO ON", "TORONTO, ON", "ON", a short store number, or
# a marker like "(REFUND)" (the amount's sign already says so).
TRAILING_PLACE = re.compile(
    r"[\s,]+(?:" + "|".join(PROVINCES.split()) + "|" + "|".join(CITIES) + r"|\d{1,4}|\(\w+\))"
    r"[\s,.]*$",
    re.IGNORECASE,
)
# Kept in capitals when an all-caps name is put in title case.
ACRONYMS = {"ATM", "BMO", "CIBC", "RBC", "TD", "HSBC", "LCBO", "IGA", "KFC", "TTC", "GO", "CA"}

UNKNOWN_MERCHANT = "Unknown"


def collapse(text):
    return " ".join(text.split())


def strip_identifiers(text):
    """The text with long digit runs and card numbers removed."""
    while ACCOUNT_NUMBER_SHAPE.search(text):
        text = IDENTIFIER.sub(" ", text)
    return collapse(text)


def is_e_transfer(description):
    return bool(E_TRANSFER.search(description))


def clean_merchant(description, amount):
    """A merchant name to show and match rules on: bank codes, processor prefixes, store
    numbers and the store's city and province removed, and an all-caps name in title case.
    E-transfers and transfers between people never carry the counterparty's name: it stays
    only in the encrypted raw description."""
    direction = "sent" if amount < 0 else "received"
    if is_e_transfer(description):
        return f"E-transfer ({direction})"
    if PERSON_TRANSFER.search(description):
        return f"Transfer ({direction})"
    text = CIBC_PREFIX.sub(" ", description.strip())
    text = STORE_NUMBER.sub(" ", BANK_CODE.sub(" ", text))
    text = PROCESSOR_PREFIX.sub("", strip_identifiers(text))
    text = strip_place(text)
    if text == text.upper():
        text = title_case(text)
    return text[:100].strip() or UNKNOWN_MERCHANT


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
