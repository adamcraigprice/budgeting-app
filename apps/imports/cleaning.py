"""Identifier stripping and basic merchant cleanup for imported rows. Runs before anything is
saved, so full account, card, transit and institution numbers never reach the database."""

import re

from apps.core.validators import ACCOUNT_NUMBER_SHAPE

# Card numbers in groups of four, or any run of five or more digits.
IDENTIFIER = re.compile(r"\d{4}(?:[ -]\d{4}){2,}|\d{5,}")
# BMO's transaction codes: [DN] debit, [CW] withdrawal, [PR] purchase, ...
BANK_CODE = re.compile(r"\[[A-Z]{2}\]")
STORE_NUMBER = re.compile(r"#\s*\d+")
E_TRANSFER = re.compile(r"\be[\s-]?(?:transfer|trnsfr|tfr|trf)\b", re.IGNORECASE)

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
    """A merchant name to show and match rules on. E-transfers never carry the counterparty's
    name: it stays only in the encrypted raw description."""
    if is_e_transfer(description):
        return "E-transfer (sent)" if amount < 0 else "E-transfer (received)"
    text = STORE_NUMBER.sub(" ", BANK_CODE.sub(" ", description))
    text = strip_identifiers(text)[:100].strip()
    return text or UNKNOWN_MERCHANT
