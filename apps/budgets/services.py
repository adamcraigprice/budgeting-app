"""Writes to budgets. Every function takes an Actor and audits through core."""

from django.db import transaction
from django.utils import timezone

from apps.core import services

from .models import Budget, RolloverEntry, RolloverMode
from .periods import Span


def _rollover_since(mode, period):
    """Rollover counts from the start of the period it was turned on in, never backdated."""
    if mode == RolloverMode.NONE:
        return None
    return Span.containing(period, timezone.localdate()).start


def create_budget(actor, **fields):
    mode = fields.get("rollover_mode", RolloverMode.NONE)
    fields["rollover_since"] = _rollover_since(mode, fields.get("period", Budget().period))
    return services.create(actor, Budget, **fields)


@transaction.atomic
def update_budget(actor, budget, **fields):
    """Changing the rollover mode or the period length starts a new run: the carry resets and
    rollover counts from the current period. A new period length drops the earlier run's
    entries that overlap the new run."""
    stored = Budget.objects.get(pk=budget.pk)
    mode = fields.get("rollover_mode", budget.rollover_mode)
    period = fields.get("period", budget.period)
    if mode != stored.rollover_mode or period != stored.period:
        since = _rollover_since(mode, period)
        fields["rollover_since"] = since
        if period != stored.period:
            start = since or Span.containing(period, timezone.localdate()).start
            for entry in stored.rollover_entries.filter(period_end__gte=start):
                services.delete(actor, entry)
    return services.update(actor, budget, **fields)


def delete_budget(actor, budget):
    services.delete(actor, budget)


def save_rollover_entry(actor, budget, entry, fields):
    """Creates or re-settles one period's entry (`rollover.settle`, as the system)."""
    fields = {**fields, "settled_at": timezone.now()}
    if entry is None:
        return services.create(actor, RolloverEntry, user=budget.user, budget=budget, **fields)
    return services.update(actor, entry, **fields)


def delete_rollover_entry(actor, entry):
    services.delete(actor, entry)
