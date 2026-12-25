"""Amounts, days and lists as an answer says them, for the ready-made lines the tools send."""

from decimal import Decimal


def money(amount):
    amount = Decimal(amount)
    return f"{'-' if amount < 0 else ''}${abs(amount):,.2f}"


PER = {
    "daily": "a day",
    "weekly": "a week",
    "biweekly": "every 2 weeks",
    "semimonthly": "twice a month",
    "monthly": "a month",
    "quarterly": "every 3 months",
    "yearly": "a year",
}


def per(amount, frequency):
    """ "$11.99 a month"; a one-time cost is "$50.00 once"."""
    return f"{money(amount)} {PER.get(frequency, 'once')}"


def months(first, last):
    """ "Sep to Nov 2026", or "Dec 2026 to Jan 2027", for two days' months."""
    if (first.year, first.month) == (last.year, last.month):
        return f"{last:%b %Y}"
    return f"{first:%b}{'' if first.year == last.year else f' {first.year}'} to {last:%b %Y}"


def day(when, today):
    """ "Dec 23", or "Feb 24, 2027" outside this year."""
    words = f"{when:%b} {when.day}"
    return words if when.year == today.year else f"{words}, {when.year}"


def listed(items):
    """ "a", "a and b", "a, b and c"."""
    items = list(items)
    return " and ".join([", ".join(items[:-1]), items[-1]]) if len(items) > 1 else "".join(items)
