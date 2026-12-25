"""The account cash purchases go in: one kept by hand and called just "Cash". It's made with the
first purchase that needs it, picked on the add form or proposed by the assistant."""

from apps.core.money import Currency

from . import services
from .lookup import says
from .models import INVESTMENT_GROUPS, Account, AccountType, Source

NEW_CASH = "Cash (a new account)"  # how a list of accounts offers it


def called_cash(user):
    """The user's open accounts called just "Cash", linked and investment ones too: with one of
    these, a new one would be a second "Cash" in their lists."""
    accounts = Account.objects.for_user(user).filter(archived=False)
    return [account for account in accounts if says(account.name, "cash")]


def cash_account(user):
    """The one cash purchases can go in, if the user has it."""
    usable = (a for a in called_cash(user) if not a.is_plaid and a.group not in INVESTMENT_GROUPS)
    return next(usable, None)


def new_cash_account(user):
    """The one they'd get, not saved: `opened` saves it with its first transaction."""
    return Account(
        user=user,
        source=Source.MANUAL,
        name="Cash",
        type=AccountType.OTHER,
        currency=Currency.CAD,
    )


def opened(actor, account):
    """`account`, saved now if it's a new Cash account and none was made in the meantime."""
    if not account._state.adding:
        return account
    return cash_account(account.user) or services.create_account(
        actor,
        user=account.user,
        source=account.source,
        name=account.name,
        type=account.type,
        currency=account.currency,
    )
