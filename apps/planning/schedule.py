"""When a dated amount (an income period or a recurring expense) is paid: every date from its
start date to its end date (both included) at its frequency, and those dates inside a span."""

import calendar
from datetime import date, timedelta
from decimal import Decimal

from django.db import models


class Frequency(models.TextChoices):
    ONCE = "once", "Once"
    WEEKLY = "weekly"
    BIWEEKLY = "biweekly", "Every 2 weeks"
    SEMIMONTHLY = "semimonthly", "Twice a month"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly", "Every 3 months"
    YEARLY = "yearly"


def _on_day(year, month, day):
    """That day of the month, or the month's last day when it's shorter (the 31st in June is
    the 30th)."""
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def _months(start, end):
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        yield year, month
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)


def dates_between(frequency, start_date, end_date, span_start, span_end):
    """Payment dates of something paid at `frequency` from `start_date` until `end_date` (None
    means no end) that fall from `span_start` to `span_end`, in order.

    Weekly and every 2 weeks count from the start date. Monthly is paid on the start date's day
    (the last day in a shorter month), yearly on its day and month. Twice a month is paid on the
    start date's day and 15 days from it in the same month (the 1st and 16th, the 20th and 5th).
    Every 3 months is paid on the start date's day in its month and every third month after."""
    first = max(start_date, span_start)
    last = span_end if end_date is None else min(end_date, span_end)
    if first > last:
        return []
    if frequency == Frequency.ONCE:
        return [start_date] if first <= start_date <= last else []
    if frequency in (Frequency.WEEKLY, Frequency.BIWEEKLY):
        step = 7 if frequency == Frequency.WEEKLY else 14
        skip = -(-(first - start_date).days // step)  # steps before the first date in range
        day = start_date + timedelta(days=skip * step)
        found = []
        while day <= last:
            found.append(day)
            day += timedelta(days=step)
        return found
    day = start_date.day
    if frequency == Frequency.MONTHLY:
        days = [day]
    elif frequency == Frequency.SEMIMONTHLY:
        days = sorted({day, day + 15 if day <= 15 else day - 15})
    elif frequency == Frequency.QUARTERLY:
        return [
            d
            for year, month in _months(first, last)
            if (year * 12 + month - start_date.year * 12 - start_date.month) % 3 == 0
            for d in [_on_day(year, month, day)]
            if first <= d <= last
        ]
    elif frequency == Frequency.YEARLY:
        candidates = [
            _on_day(first.year + n, start_date.month, day)
            for n in range(last.year - first.year + 1)
        ]
        return [d for d in candidates if first <= d <= last]
    else:
        raise ValueError(f"Unknown frequency {frequency!r}")
    found = []
    for year, month in _months(first, last):
        for d in sorted({_on_day(year, month, n) for n in days}):
            if first <= d <= last:
                found.append(d)
    return found


# Payments a year at each repeating frequency, for monthly equivalents (display only: the plan
# counts real payment dates).
PAYMENTS_PER_YEAR = {
    Frequency.WEEKLY: 52,
    Frequency.BIWEEKLY: 26,
    Frequency.SEMIMONTHLY: 24,
    Frequency.MONTHLY: 12,
    Frequency.QUARTERLY: 4,
    Frequency.YEARLY: 1,
}


def interval_days(frequency):
    """The usual days between payments: exact for weekly and every 2 weeks, an average for the
    calendar-based frequencies (a month is 365/12 days)."""
    if frequency == Frequency.WEEKLY:
        return Decimal(7)
    if frequency == Frequency.BIWEEKLY:
        return Decimal(14)
    return Decimal(365) / PAYMENTS_PER_YEAR[frequency]


def next_date(frequency, start_date, after):
    """The first payment date after `after` of something paid at `frequency` from
    `start_date` with no end, or None for a one-off."""
    if frequency == Frequency.ONCE:
        return start_date if start_date > after else None
    found = dates_between(
        frequency, start_date, None, after + timedelta(days=1), after + timedelta(days=400)
    )
    return found[0] if found else None
