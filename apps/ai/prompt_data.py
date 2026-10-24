"""What the AI may see of stored data, as plain dicts ready for a prompt (decisions.md, "AI data
rules wording"). Prompt builders take rows through these functions and never read a model's
fields themselves, so raw bank text, account names, last 4 digits, notes, Plaid IDs and tokens
can't reach a prompt by accident.

Every public function here is a prompt builder the leak tests cover (tests/leak/): adding one
without a leak case there fails `test_every_prompt_builder_has_a_leak_case`."""

from apps.banking.models import BalanceSnapshot
from apps.imports.cleaning import p2p_processor

__all__ = ["account", "transaction"]


def _processor(row):
    """The person-to-person processor ("PayPal", "Venmo", ...) a row went through, or None.
    Its merchant text can carry a person's handle ("PAYPAL *JQUINLAN"), so `transaction` sends
    only this name, and nobody asks the AI to tidy such a row's merchant name."""
    return p2p_processor(row.raw_description, row.merchant_name)


def transaction(row):
    """A saved transaction or a pending import row: date, cleaned merchant name (only the
    processor's name for a person-to-person processor's row), amount, currency and category
    name (None when uncategorized)."""
    currency = getattr(row, "currency", None) or row.batch.account.currency
    return {
        "date": row.date.isoformat(),
        "merchant": _processor(row) or row.merchant_name,
        "amount": str(row.amount),
        "currency": currency,
        "category": row.category.name if row.category_id else None,
    }


def account(account):
    """An account's type, currency and latest balance (None when it has none), never its name,
    institution or numbers."""
    latest = BalanceSnapshot.objects.filter(account=account).order_by("-date").first()
    return {
        "type": account.type,
        "currency": account.currency,
        "balance": str(latest.balance) if latest else None,
    }
