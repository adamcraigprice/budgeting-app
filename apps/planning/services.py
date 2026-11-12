"""Writes to income periods, recurring expenses, tuition years, terms, trips and contribution
room. Every function takes an Actor and audits through core."""

from django.db import transaction

from apps.core import services
from apps.transactions.models import Category, CategoryKind

from .models import (
    Basis,
    ContributionRoom,
    ExpenseSource,
    IncomeKind,
    IncomePeriod,
    RecurringDismissal,
    RecurringExpense,
    Term,
    TermKind,
    Trip,
    TuitionYear,
)
from .schedule import Frequency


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


def confirm_detected(actor, candidate, *, is_subscription, user=None):
    """A recurring expense (source detected) from a detected candidate (planning/recurring.py):
    the latest charge in CAD, its frequency, from the latest charge's date with no end, the
    charges' most common category, and the cleaned merchant name as label and merchant."""
    return services.create(
        actor,
        RecurringExpense,
        user=user or actor.user,
        label=candidate.merchant_name,
        merchant=candidate.merchant_name,
        amount=candidate.amount,
        frequency=candidate.frequency,
        start_date=candidate.last_date,
        end_date=None,
        category=candidate.category,
        is_subscription=is_subscription,
        source=ExpenseSource.DETECTED,
    )


def dismiss_detected(actor, candidate, user=None):
    """Remembers that this merchant's recurring charge isn't one to plan for."""
    return services.create(
        actor,
        RecurringDismissal,
        user=user or actor.user,
        merchant_key=candidate.merchant_key,
        merchant_name=candidate.merchant_name,
    )


def restore_dismissed(actor, dismissal):
    """Offers the merchant again (if its charges still look recurring)."""
    services.delete(actor, dismissal)


def create_tuition(actor, **fields):
    return services.create(actor, TuitionYear, **fields)


def update_tuition(actor, row, **fields):
    return services.update(actor, row, **fields)


def delete_tuition(actor, row):
    services.delete(actor, row)


def create_room(actor, **fields):
    return services.create(actor, ContributionRoom, **fields)


def update_room(actor, row, **fields):
    return services.update(actor, row, **fields)


def delete_room(actor, row):
    services.delete(actor, row)


def create_trip(actor, **fields):
    return services.create(actor, Trip, **fields)


def update_trip(actor, trip, **fields):
    return services.update(actor, trip, **fields)


def delete_trip(actor, trip):
    """Deletes the trip only: its expenses stay, and go back to the automatic one-off rule."""
    services.delete(actor, trip)


def create_term(actor, **fields):
    return services.create(actor, Term, **fields)


def update_term(actor, term, **fields):
    return services.update(actor, term, **fields)


def delete_term(actor, term):
    """Deletes the term only: its income and expenses stay in the plan, unlinked."""
    services.delete(actor, term)


def _expense_category(owner, name):
    """The owner's active expense category with this name (any case), or None."""
    return (
        Category.objects.for_user(owner)
        .filter(kind=CategoryKind.EXPENSE, archived=False, name__iexact=name)
        .first()
    )


@transaction.atomic
def create_term_from_template(
    actor,
    *,
    kind,
    name,
    start_date,
    end_date,
    pay=None,
    pay_basis=None,
    pay_frequency=Frequency.BIWEEKLY,
    rent=None,
    tuition=None,
    user=None,
):
    """A term with the items its template fills in, all linked to it, in one transaction:
    pay from the term's start to its end (a co-op's is kind co-op and gross by default, a
    school term's part-time pay is side income and net by default), monthly rent on the start
    date's day for the term, and a school term's tuition once on its start date. Rent and
    tuition go in the owner's Rent and Education categories when they have them. Returns the
    term and the items made."""
    owner = user or actor.user
    term = services.create(
        actor, Term, user=owner, kind=kind, name=name, start_date=start_date, end_date=end_date
    )
    dates = {"start_date": start_date, "end_date": end_date, "term": term}
    school = kind == TermKind.SCHOOL
    items = []
    if pay:
        items.append(
            services.create(
                actor,
                IncomePeriod,
                user=owner,
                label=f"Part-time pay, {name}" if school else name,
                kind=IncomeKind.SIDE if school else IncomeKind.COOP,
                amount=pay,
                basis=pay_basis or (Basis.NET if school else Basis.GROSS),
                frequency=pay_frequency,
                **dates,
            )
        )
    if rent:
        items.append(
            services.create(
                actor,
                RecurringExpense,
                user=owner,
                label=f"Rent, {name}",
                amount=rent,
                frequency=Frequency.MONTHLY,
                category=_expense_category(owner, "Rent"),
                **dates,
            )
        )
    if tuition and school:
        items.append(
            services.create(
                actor,
                RecurringExpense,
                user=owner,
                label=f"Tuition, {name}",
                amount=tuition,
                frequency=Frequency.ONCE,
                category=_expense_category(owner, "Education"),
                **dates,
            )
        )
    return term, items
