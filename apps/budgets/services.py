"""Writes to budgets. Every function takes an Actor and audits through core."""

from apps.core import services

from .models import Budget


def create_budget(actor, **fields):
    return services.create(actor, Budget, **fields)


def update_budget(actor, budget, **fields):
    return services.update(actor, budget, **fields)


def delete_budget(actor, budget):
    services.delete(actor, budget)
