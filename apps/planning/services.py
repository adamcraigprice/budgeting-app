"""Writes to income periods, recurring expenses and tuition years. Every function takes an
Actor and audits through core."""

from apps.core import services

from .models import IncomePeriod, RecurringExpense, TuitionYear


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


def create_tuition(actor, **fields):
    return services.create(actor, TuitionYear, **fields)


def update_tuition(actor, row, **fields):
    return services.update(actor, row, **fields)


def delete_tuition(actor, row):
    services.delete(actor, row)
