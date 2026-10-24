"""Budget periods: the day, week (Monday to Sunday) or calendar month containing a date, and
converting an amount from one period length to another."""

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db import models
from django.utils import timezone


class Period(models.TextChoices):
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"


# A period's amount per day, as (multiplier, divisor): a month is 12/365 of a year's days.
# Weeks start on Monday until UserSettings lets users choose.
PER_DAY = {Period.DAILY: (1, 1), Period.WEEKLY: (1, 7), Period.MONTHLY: (12, 365)}

CENT = Decimal("0.01")


def convert(amount, from_period, span):
    """`amount` per `from_period` as an amount for `span`, to the cent. Exact when the periods
    match; otherwise its daily rate times the span's days ($300 a month is $69.04 a week, $5
    a day is $155.00 in October)."""
    if from_period == span.period:
        return amount
    multiplier, divisor = PER_DAY[from_period]
    total = amount * multiplier * span.days / divisor
    return total.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Span:
    """One concrete period: first and last day, both included."""

    period: str
    start: date
    end: date

    @classmethod
    def containing(cls, period, day):
        if period == Period.DAILY:
            return cls(period, day, day)
        if period == Period.WEEKLY:
            start = day - timedelta(days=day.weekday())
            return cls(period, start, start + timedelta(days=6))
        if period == Period.MONTHLY:
            last = calendar.monthrange(day.year, day.month)[1]
            return cls(period, day.replace(day=1), day.replace(day=last))
        raise ValueError(f"Unknown period {period!r}")

    def previous(self):
        return Span.containing(self.period, self.start - timedelta(days=1))

    def next(self):
        return Span.containing(self.period, self.end + timedelta(days=1))

    @property
    def days(self):
        return (self.end - self.start).days + 1

    def __contains__(self, day):
        return self.start <= day <= self.end

    @property
    def label(self):
        if self.period == Period.DAILY:
            return f"{self.start:%a} {self.start.day} {self.start:%b %Y}"
        if self.period == Period.WEEKLY:
            if self.start.year != self.end.year:
                first = f"{self.start.day} {self.start:%b %Y}"
            elif self.start.month != self.end.month:
                first = f"{self.start.day} {self.start:%b}"
            else:
                first = str(self.start.day)
            return f"{first} – {self.end.day} {self.end:%b %Y}"
        return f"{self.start:%B %Y}"

    @property
    def relative_name(self):
        """Today, this week or this month when the span holds today's date, else None."""
        names = {Period.DAILY: "today", Period.WEEKLY: "this week", Period.MONTHLY: "this month"}
        return names[self.period] if timezone.localdate() in self else None
