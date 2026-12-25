"""Which of the user's accounts they mean by "BMO", "my CIBC account" or "savings". Matched here
in Python: account and bank names are never sent to the AI, so the assistant can only pass on
the user's own words."""

import re

from apps.imports.parsers.details import BANKS, bank_named

from .models import Account

FILLER = frozenset("a an account accounts at bank in into from my of on our the to".split())
WORD = re.compile(r"[^\W_]+")


def _words(text):
    return [word for word in WORD.findall(text.casefold()) if word not in FILLER]


def says(text, *phrases):
    """Whether `text` comes to one of `phrases`, filler and case aside ("my Cash account" says
    "cash")."""
    words = _words(text)
    return bool(words) and any(words == _words(phrase) for phrase in phrases)


def accounts_called(user, text):
    """The user's accounts `text` could mean: the bank it names, if any, and every other word in
    the account's name, bank or type. [] when nothing fits or `text` says nothing."""
    bank = bank_named([text])
    rest = text
    for name, pattern in BANKS:
        if name == bank:
            rest = pattern.sub(" ", text)
    wanted = _words(rest)
    if not bank and not wanted:
        return []
    found = []
    for account in Account.objects.for_user(user):
        said = f"{account.name} {account.institution_name}"
        if bank and bank != bank_named([said]):
            continue
        words = _words(f"{said} {account.get_type_display()}")
        if all(any(word.startswith(each) for word in words) for each in wanted):
            found.append(account)
    return found


def account_meant(user, text, among=None):
    """The accounts still open that `text` could mean when it has to be one: the one with exactly
    that name, else every one it could mean. `among` leaves out those it can't be. More than one
    means asking: the caller never picks."""
    found = [a for a in accounts_called(user, text) if not a.archived]
    if among is not None:
        found = [a for a in found if among(a)]
    return [a for a in found if says(text, a.name)] or found
