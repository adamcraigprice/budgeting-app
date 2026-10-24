"""Turns a Plaid account into the fields of a `banking.Account`. Pure functions, no Plaid calls."""

import re

from apps.banking.models import AccountType
from apps.core.money import Currency
from apps.imports.cleaning import strip_identifiers

DEFAULT_NAME = "Linked account"

# (Plaid type, subtype) first, then the type alone. Subtypes are Plaid's lowercase names.
SUBTYPES = {
    ("depository", "checking"): AccountType.CHEQUING,
    ("depository", "savings"): AccountType.SAVINGS,
    ("depository", "cd"): AccountType.SAVINGS,
    ("depository", "gic"): AccountType.SAVINGS,
    ("depository", "money market"): AccountType.SAVINGS,
    ("depository", "cash management"): AccountType.SAVINGS,
    ("depository", "hsa"): AccountType.SAVINGS,
    ("depository", "prepaid"): AccountType.OTHER,
    ("credit", "credit card"): AccountType.CREDIT_CARD,
    ("credit", "paypal"): AccountType.CREDIT_CARD,
    ("loan", "line of credit"): AccountType.LINE_OF_CREDIT,
    ("loan", "home equity"): AccountType.LINE_OF_CREDIT,
    ("loan", "overdraft"): AccountType.LINE_OF_CREDIT,
    ("investment", "tfsa"): AccountType.TFSA,
    ("investment", "fhsa"): AccountType.FHSA,
    ("investment", "rrsp"): AccountType.RRSP,
    # Registered retirement accounts that grew out of an RRSP or a pension: same group.
    ("investment", "rrif"): AccountType.RRSP,
    ("investment", "lira"): AccountType.RRSP,
    ("investment", "lrsp"): AccountType.RRSP,
    ("investment", "lif"): AccountType.RRSP,
    ("investment", "lrif"): AccountType.RRSP,
    ("investment", "prif"): AccountType.RRSP,
    ("investment", "rlif"): AccountType.RRSP,
}

TYPES = {
    "depository": AccountType.CHEQUING,
    "credit": AccountType.CREDIT_CARD,
    "loan": AccountType.LOAN,
    # RESP, RDSP, brokerage and the rest; the user can change the type afterwards.
    "investment": AccountType.NON_REGISTERED,
}

LAST4 = re.compile(r"\d{4}")


def account_type(plaid_type, subtype):
    return SUBTYPES.get((plaid_type, subtype)) or TYPES.get(plaid_type, AccountType.OTHER)


def account_fields(account, institution_name=""):
    """The Account fields for a `client.PlaidAccount`, or None when its currency isn't one the
    app keeps (CAD or USD). Names lose any account numbers; only an exact 4-digit mask is kept."""
    if account.currency not in Currency.values:
        return None
    name = clean_text(account.name) or clean_text(account.official_name) or DEFAULT_NAME
    return {
        "name": name,
        "type": account_type(account.type, account.subtype),
        "currency": account.currency,
        "last4": account.mask if LAST4.fullmatch(account.mask) else "",
        "institution_name": clean_text(institution_name)[:100],
    }


def clean_text(text):
    return strip_identifiers(text or "")
