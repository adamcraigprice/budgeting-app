"""Writes to income periods and recurring expenses. Every function takes an Actor and audits
through core."""

from apps.core import services

from .models import IncomePeriod, RecurringExpense


def create_income(actor, **fields):
    return services.create(actor, IncomePeriod, **fields)


def update_income(actor, income, **fields):
    return services.update(actor, income, **fields)


def delete_income(actor, income):
    services.delete(actor, income)


def create_expense(actor, **fields):
    return services.create(actor, RecurringExpense, **fields)


def update_expense(actor, expense, **fields):
    return services.update(actor, expense, **fields)


def delete_expense(actor, expense):
    services.delete(actor, expense)
