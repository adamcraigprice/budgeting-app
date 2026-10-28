"""Insight cards are computed on the fly (cards.py); only a dismissal is stored, so a dismissed
card stays gone for its period. Check-ins (checkins.py) are kept with the numbers they were
written from, until the user deletes one, and so are monthly summaries (summaries.py)."""

import json

from django.db import models
from django.urls import reverse

from apps.core.fields import EncryptedTextField
from apps.core.models import OwnedModel


class CardKind(models.TextChoices):
    BUDGET_PACE = "budget_pace", "Budget on pace to overspend"
    CATEGORY_UP = "category_up", "Category up on last month"
    PROJECTION = "projection", "Month-end projection over plan"
    RECURRING = "recurring", "New recurring charge or price increase"
    GOAL_BEHIND = "goal_behind", "Goal or fund behind"
    ROOM = "room", "Contribution room warning"
    GOOD_NEWS = "good_news", "Good news"
    RECONNECT = "reconnect", "Bank connection needs reconnecting"


class InsightCard(OwnedModel):
    """A dismissed insight card: its kind and period key (the period plus what the card is
    about, e.g. "2026-10-26:<budget id>"). The card is hidden while that key comes up."""

    kind = models.CharField(max_length=20, choices=CardKind.choices)
    period_key = models.CharField(max_length=100)
    dismissed_at = models.DateTimeField()

    class Meta:
        ordering = ["-dismissed_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "kind", "period_key"], name="one_dismissal_per_card"
            )
        ]

    def __str__(self):
        return f"Dismissed {self.kind}"


class CheckInKind(models.TextChoices):
    WEEKLY = "weekly"
    MONTHLY = "monthly"


class WrittenBy(models.TextChoices):
    TEMPLATE = "template"
    AI = "ai", "AI"


class CheckIn(OwnedModel):
    """A weekly check-in or a monthly summary: the numbers it was written from (enc, JSON,
    amounts as text) and its text (enc), from the AI or the template."""

    kind = models.CharField(max_length=10, choices=CheckInKind.choices)
    period_start = models.DateField()
    period_end = models.DateField()
    numbers = EncryptedTextField()
    text = EncryptedTextField()
    written_by = models.CharField(max_length=10, choices=WrittenBy.choices)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-period_start", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "kind", "period_start"], name="one_checkin_per_period"
            )
        ]

    def __str__(self):
        return "Monthly summary" if self.is_monthly else "Weekly check-in"

    def get_absolute_url(self):
        return reverse("checkin_detail", kwargs={"pk": self.pk})

    @property
    def numbers_data(self):
        return json.loads(self.numbers)

    @property
    def is_monthly(self):
        return self.kind == CheckInKind.MONTHLY

    @property
    def noun(self):
        return "summary" if self.is_monthly else "check-in"

    @property
    def label(self):
        if self.is_monthly:
            return f"{self.period_start:%B %Y} summary"
        start, end = self.period_start, self.period_end
        if start.year != end.year:
            first = f"{start.day} {start:%b %Y}"
        elif start.month != end.month:
            first = f"{start.day} {start:%b}"
        else:
            first = str(start.day)
        return f"Week of {first}–{end.day} {end:%b %Y}"
