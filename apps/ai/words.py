"""Amounts, days and lists as an answer says them, for the ready-made lines the tools send."""

from decimal import Decimal


def money(amount):
    amount = Decimal(amount)
    return f"{'-' if amount < 0 else ''}${abs(amount):,.2f}"


def day(when, today):
    """ "Dec 23", or "Feb 24, 2027" outside this year."""
    words = f"{when:%b} {when.day}"
    return words if when.year == today.year else f"{words}, {when.year}"


def listed(items):
    """ "a", "a and b", "a, b and c"."""
    items = list(items)
    return " and ".join([", ".join(items[:-1]), items[-1]]) if len(items) > 1 else "".join(items)
