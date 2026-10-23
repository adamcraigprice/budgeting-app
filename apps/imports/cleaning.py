"""Identifier stripping and basic merchant cleanup for imported rows. Runs before anything is
saved, so full account, card, transit and institution numbers never reach the database."""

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
E_TRANSFER = re.compile(r"\be[\s-]?(?:transfer|trnsfr|tfr|trf)\b", re.IGNORECASE)
# Wealthsimple's transfers between people ("Received from Jane Example").
PERSON_TRANSFER = re.compile(r"^(?:received from|sent to)\s", re.IGNORECASE)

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
    """A merchant name to show and match rules on. E-transfers and transfers between people
    never carry the counterparty's name: it stays only in the encrypted raw description."""
    direction = "sent" if amount < 0 else "received"
    if is_e_transfer(description):
        return f"E-transfer ({direction})"
    if PERSON_TRANSFER.search(description):
        return f"Transfer ({direction})"
    text = CIBC_PREFIX.sub(" ", description.strip())
    text = STORE_NUMBER.sub(" ", BANK_CODE.sub(" ", text))
    text = strip_identifiers(text)[:100].strip()
    return text or UNKNOWN_MERCHANT
