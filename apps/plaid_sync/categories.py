"""Plaid's personal finance categories mapped to the default categories, and the order synced
rows are categorized in: the user's exact learned rule, then Plaid's category, then a learned
rule for a similar name or a built-in keyword rule (transactions/rules.py)."""

from decimal import Decimal

from apps.imports.cleaning import PERSON_TRANSFER, is_e_transfer
from apps.transactions.models import CategoryKind, CategorySource
from apps.transactions.rules import Suggestion

# Plaid's confidence level to ours (rules.LOW_CONFIDENCE is 0.80).
CONFIDENCE = {
    "VERY_HIGH": Decimal("0.95"),
    "HIGH": Decimal("0.85"),
    "MEDIUM": Decimal("0.70"),
    "LOW": Decimal("0.50"),
}
UNKNOWN_CONFIDENCE = Decimal("0.70")

TRANSFER = ("Transfer", CategoryKind.TRANSFER)
# Detailed categories first, then primaries. Anything else gets no category from Plaid.
DETAILED = {
    "INCOME_WAGES": ("Pay", CategoryKind.INCOME),
    "INCOME_DIVIDENDS": ("Interest & dividends", CategoryKind.INCOME),
    "INCOME_INTEREST_EARNED": ("Interest & dividends", CategoryKind.INCOME),
    "LOAN_PAYMENTS_CREDIT_CARD_PAYMENT": TRANSFER,
    "FOOD_AND_DRINK_GROCERIES": ("Groceries", CategoryKind.EXPENSE),
    "GENERAL_SERVICES_EDUCATION": ("Education", CategoryKind.EXPENSE),
    "GOVERNMENT_AND_NON_PROFIT_DONATIONS": ("Gifts & donations", CategoryKind.EXPENSE),
    "TRANSPORTATION_GAS": ("Car", CategoryKind.EXPENSE),
    "TRANSPORTATION_PARKING": ("Car", CategoryKind.EXPENSE),
    "TRANSPORTATION_TOLLS": ("Car", CategoryKind.EXPENSE),
    "RENT_AND_UTILITIES_RENT": ("Rent", CategoryKind.EXPENSE),
    "RENT_AND_UTILITIES_TELEPHONE": ("Phone & internet", CategoryKind.EXPENSE),
    "RENT_AND_UTILITIES_INTERNET_AND_CABLE": ("Phone & internet", CategoryKind.EXPENSE),
}
PRIMARY = {
    "INCOME": ("Other income", CategoryKind.INCOME),
    "TRANSFER_IN": TRANSFER,
    "TRANSFER_OUT": TRANSFER,
    "BANK_FEES": ("Fees & interest", CategoryKind.EXPENSE),
    "ENTERTAINMENT": ("Entertainment", CategoryKind.EXPENSE),
    "FOOD_AND_DRINK": ("Dining", CategoryKind.EXPENSE),
    "GENERAL_MERCHANDISE": ("Shopping", CategoryKind.EXPENSE),
    "HOME_IMPROVEMENT": ("Shopping", CategoryKind.EXPENSE),
    "MEDICAL": ("Health", CategoryKind.EXPENSE),
    "PERSONAL_CARE": ("Personal care", CategoryKind.EXPENSE),
    "TRANSPORTATION": ("Transit", CategoryKind.EXPENSE),
    "TRAVEL": ("Travel", CategoryKind.EXPENSE),
    "RENT_AND_UTILITIES": ("Utilities", CategoryKind.EXPENSE),
}


def mapped(synced):
    """The (default category name, kind) Plaid's category maps to, or None."""
    return DETAILED.get(synced.category_detailed) or PRIMARY.get(synced.category_primary)


def looks_like_transfer(synced):
    """Plaid says money moved between accounts (or paid a credit card)."""
    return mapped(synced) == TRANSFER


def is_person_transfer(raw_description):
    return is_e_transfer(raw_description) or bool(PERSON_TRANSFER.search(raw_description))


def plaid_suggestion(categorizer, synced, amount, raw_description):
    """The default category Plaid's category maps to, or None. Income categories need money
    in. An e-transfer or a transfer between people is never put in Transfer from Plaid's word
    alone: rent paid by e-transfer is spending."""
    name_and_kind = mapped(synced)
    if name_and_kind is None:
        return None
    name, kind = name_and_kind
    if kind == CategoryKind.INCOME and amount <= 0:
        return None
    if name_and_kind == TRANSFER and is_person_transfer(raw_description):
        return None
    category = categorizer.default_category(name, kind)
    if category is None:
        return None
    confidence = CONFIDENCE.get(synced.category_confidence, UNKNOWN_CONFIDENCE)
    return Suggestion(category, CategorySource.PLAID, confidence)


def suggest(categorizer, synced, merchant_name, amount, raw_description):
    """A Suggestion for a synced row, or None."""
    return (
        categorizer.exact(merchant_name)
        or plaid_suggestion(categorizer, synced, amount, raw_description)
        or categorizer.inexact(merchant_name, amount)
    )
