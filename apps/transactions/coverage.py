"""Which months and weeks the user's transactions cover. An average or a comparison counts only
those: a history that starts on November 28 has no November to compare with, and averaging its
three days in as a month would make every figure after it look high.

A month counts when the transactions start by its 7th day, a week by its 3rd (nobody buys
something every day, so a later start by a day or two is still a full one)."""

from datetime import timedelta

from apps.budgets.periods import Period

from .models import Transaction

# The last day of the period, counted from 1, a history can start on and still cover it.
START_BY = {Period.MONTHLY: 7, Period.WEEKLY: 3, Period.DAILY: 1}


def first_transaction_date(user):
    return (
        Transaction.objects.for_user(user).order_by("date").values_list("date", flat=True).first()
    )


def covers(first, span):
    """Whether a history whose first transaction is dated `first` (None: there is none) covers
    `span` from its start."""
    return first is not None and first <= span.start + timedelta(days=START_BY[span.period] - 1)


def covered_before(first, span, count):
    """Up to `count` periods right before `span` that a history starting on `first` covers,
    oldest first."""
    spans = []
    while len(spans) < count and covers(first, span := span.previous()):
        spans.insert(0, span)
    return spans
