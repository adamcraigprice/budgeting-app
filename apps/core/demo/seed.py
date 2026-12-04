"""Builds the demo user from `statements.Story` through the app's own services: the statements
go through the real import pipeline (create_batch, then confirm_group with the picks a user
would make on the review, which teach the merchant rules), and every other row through its
app's audited service. Only the demo user is ever written or deleted."""

from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal

from allauth.account.models import EmailAddress
from django.db import transaction as db_transaction

from apps.banking import services as banking
from apps.budgets import rollover
from apps.budgets import services as budgets
from apps.budgets.models import FundFrequency, FundKind, Period, RolloverMode
from apps.budgets.periods import Span
from apps.core import services as core_services
from apps.core.audit import Actor
from apps.imports import services as imports
from apps.planning import services as planning
from apps.planning.models import IncomeKind, RoomKind, TermKind
from apps.planning.schedule import Frequency
from apps.transactions import services as transactions
from apps.transactions.models import Category, CategoryKind, Color, Transaction
from apps.users import services as users
from apps.users.deletion import delete_account
from apps.users.models import User

from . import statements
from .statements import ACCOUNTS, EMPLOYER, Story, add_months

DEMO_EMAIL = "demo@example.com"
# A local, DEBUG-only account: the capture script signs in with it.
DEMO_PASSWORD = "copia-demo-2026"

# category, period, amount (CAD), rollover mode, rollover on since (days before today)
BUDGETS = (
    ("Coffee", Period.DAILY, "2.50", RolloverMode.CARRY_FORWARD, 6),
    ("Groceries", Period.WEEKLY, "55.00", RolloverMode.CARRY_FORWARD, 42),
    ("Dining", Period.MONTHLY, "200.00", RolloverMode.NONE, None),
    ("Shopping", Period.MONTHLY, "100.00", RolloverMode.TO_SAVINGS, 92),
    ("Entertainment", Period.MONTHLY, "30.00", RolloverMode.CARRY_FORWARD, 62),
    ("Transit", Period.MONTHLY, "50.00", RolloverMode.NONE, None),
)


@dataclass
class Seeded:
    user: User
    story: Story
    samples: list = field(default_factory=list)  # the current month's sample Statements
    held_back: bool = False


def demo_user():
    return User.objects.filter(email=DEMO_EMAIL).first()


def reset():
    """Deletes the demo user and everything they own, as Settings → Delete account does.
    Returns whether there was one."""
    user = demo_user()
    if user is None:
        return False
    delete_account(Actor.for_user(user))
    return True


@db_transaction.atomic
def seed(today, hold_back_samples=False):
    """Creates the demo user with everything in the story up to yesterday. With
    `hold_back_samples` the current month's statements of the sample accounts aren't imported,
    so the import video can upload them."""
    story = Story(today)
    user = User.objects.create_user(DEMO_EMAIL, DEMO_PASSWORD)
    EmailAddress.objects.create(user=user, email=DEMO_EMAIL, verified=True, primary=True)
    actor = Actor.for_user(user)
    users.set_term_mode(actor, True)
    users.set_checklist_dismissed(actor, True)

    dining = Category.objects.get(user=user, name="Dining")
    transactions.create_category(
        actor, name="Coffee", kind=CategoryKind.EXPENSE, parent=dining, color=Color.AMBER
    )
    categories = {category.name: category for category in Category.objects.filter(user=user)}

    accounts = {
        spec.key: banking.create_account(
            actor,
            name=spec.name,
            type=spec.type,
            currency=spec.currency,
            institution_name=spec.institution,
        )
        for spec in ACCOUNTS
    }
    result = Seeded(user, story, held_back=hold_back_samples)
    for month in story.months():
        files = story.statements(month)
        result.samples += [statement for statement in files if statement.sample]
        if hold_back_samples:
            files = [statement for statement in files if not statement.sample]
        if files:
            import_statements(actor, accounts, files, categories)

    _balances(actor, story, accounts)
    _budgets(actor, story, categories)
    _funds(actor, story, accounts)
    _plan(actor, story, categories)
    rollover.settle(Actor.system(), user, today)
    return result


def import_statements(actor, accounts, files, categories):
    """Uploads the files into one review, then confirms it the way Alex would: duplicates left
    unticked, a matched transfer kept, and the category Alex files a row under picked where the
    suggestion differs (which teaches the merchant rule). An e-transfer Alex labels is labelled
    and categorized after it's saved, so the rule is learned for the label, not for every
    e-transfer."""
    group, batches = None, []
    for statement in files:
        batch = imports.create_batch(
            actor, accounts[statement.account.key], statement.render(), group=group
        )
        group = batch.group
        batches.append((batch, statement))
    excluded, picks, to_label = [], {}, []
    for batch, statement in batches:
        rows = list(batch.rows.select_related("category").order_by("position"))
        wanted = statement.imported_rows
        if len(rows) != len(wanted):
            raise ValueError(f"{statement.filename}: {len(rows)} rows read, {len(wanted)} written.")
        for row, story_row in zip(rows, wanted, strict=True):
            if row.is_duplicate:
                excluded.append(row.pk)
            elif row.category and row.category.kind == CategoryKind.TRANSFER:
                continue
            elif story_row.label and row.merchant_name != story_row.label:
                to_label.append((batch, story_row))
            elif story_row.category and (
                row.category is None or row.category.name != story_row.category
            ):
                picks[row.pk] = categories[story_row.category]
    imports.confirm_group(actor, group, excluded=excluded, categories=picks)
    for batch, story_row in to_label:
        saved = Transaction.objects.get(
            import_batch=batch, date=story_row.day, amount=story_row.amount
        )
        transactions.set_label(actor, saved, story_row.label)
        saved.refresh_from_db()
        transactions.recategorize(actor, saved, categories[story_row.category])


def _balances(actor, story, accounts):
    """Balances as Alex would enter them: the day before the history, each month end, today;
    the TFSA's holdings on the same days (its balance is their value)."""
    for day in story.balance_days():
        for key, account in accounts.items():
            banking.record_balance(actor, account, day, story.balance(key, day))
        banking.replace_manual_holdings(actor, accounts["tfsa"], day, story.holdings[day])


def _budgets(actor, story, categories):
    """Budgets from the start of the history; rollover turned on some time ago (a new budget's
    rollover starts this period, so the start of the run is set as if it had been on since)."""
    for name, period, amount, mode, days in BUDGETS:
        budget = budgets.create_budget(
            actor,
            category=categories[name],
            period=period,
            amount=Decimal(amount),
            start_date=story.start,
            rollover_mode=mode,
        )
        if days is not None:
            since = Span.containing(period, story.today - timedelta(days=days)).start
            core_services.update(actor, budget, rollover_since=since)


def _funds(actor, story, accounts):
    today = story.today
    laptop = budgets.create_fund(
        actor,
        name="New laptop",
        target_amount=Decimal("1400.00"),
        start_date=story.coop.start,
        target_date=today + timedelta(days=150),
        starting_amount=Decimal("200.00"),
    )
    month = story.coop.start
    while month.replace(day=17) < today:
        budgets.adjust_fund(actor, laptop, Decimal("100.00"), month.replace(day=17))
        month = add_months(month, 1)

    next_term = add_months(story.school.start, 4)
    books = budgets.create_fund(
        actor,
        name=f"{statements.SEASONS[next_term.month]} term textbooks",
        target_amount=Decimal("300.00"),
        start_date=story.school.start,
        target_date=next_term + timedelta(days=7),
    )
    for days in (20, 50, 80):
        if story.school.start + timedelta(days=days) < today:
            budgets.adjust_fund(
                actor, books, Decimal("75.00"), story.school.start + timedelta(days=days)
            )

    gifts_date = today + timedelta(days=20)
    gifts = budgets.create_fund(
        actor,
        name="Holiday gifts",
        target_amount=Decimal("250.00"),
        start_date=gifts_date - timedelta(days=120),
        target_date=gifts_date,
        frequency=FundFrequency.YEARLY,
    )
    for weeks_ago in (14, 9, 4):
        budgets.adjust_fund(actor, gifts, Decimal("60.00"), today - timedelta(weeks=weeks_ago))

    budgets.create_fund(
        actor,
        name="Emergency fund",
        kind=FundKind.GOAL,
        target_amount=Decimal("3000.00"),
        start_date=story.coop.start,
        target_date=today + timedelta(days=240),
        account=accounts["cash"],
    )


def _plan(actor, story, categories):
    """Terms, income across them, recurring bills, the trip, tuition and contribution room."""
    terms = {
        term: planning.create_term(
            actor,
            kind=TermKind.COOP if term.kind == "coop" else TermKind.SCHOOL,
            name=term.name,
            start_date=term.start,
            end_date=term.end,
        )
        for term in story.terms
    }
    planning.create_income(
        actor,
        label=f"{EMPLOYER} co-op pay",
        kind=IncomeKind.COOP,
        amount=statements.COOP_PAY,
        frequency=Frequency.BIWEEKLY,
        start_date=story.paydays[0],
        end_date=story.paydays[-1],
        term=terms[story.coop],
    )
    for term in (story.earlier, story.school):
        paydays = story.ta_days(term)
        planning.create_income(
            actor,
            label="TA job",
            kind=IncomeKind.SIDE,
            amount=statements.TA_PAY,
            frequency=Frequency.MONTHLY,
            start_date=paydays[0],
            end_date=paydays[-1],
            term=terms[term],
        )
    planning.create_income(
        actor,
        label="OSAP",
        kind=IncomeKind.ONE_OFF,
        amount=statements.OSAP,
        frequency=Frequency.ONCE,
        start_date=story.osap_day,
        term=terms[story.school],
    )

    first = story.start
    for label, amount, day, category, merchant, subscription, term in (
        (
            "Rent",
            statements.RENT["school"],
            1,
            "Rent",
            "Northdale Student Rentals",
            False,
            story.school,
        ),
        ("Phone", statements.PHONE, 3, "Phone & internet", "Freedom Mobile", False, None),
        ("Spotify", Decimal("11.99"), 8, "Subscriptions", "Spotify", True, None),
        ("Netflix", Decimal("18.99"), 15, "Subscriptions", "Netflix.com", True, None),
    ):
        planning.create_expense(
            actor,
            label=label,
            amount=amount,
            frequency=Frequency.MONTHLY,
            start_date=(term.start if term else first).replace(day=day),
            end_date=term.end if term else None,
            category=categories[category],
            merchant=merchant,
            is_subscription=subscription,
            term=terms[term] if term else None,
        )

    planning.create_trip(
        actor, name=story.trip.name, start_date=story.trip.start, end_date=story.trip.end
    )
    tuition_day = story.tuition_day
    planning.create_tuition(actor, year=tuition_day.year, tuition=statements.TUITION)
    year = story.today.year
    planning.create_room(
        actor,
        kind=RoomKind.TFSA,
        year=year,
        room=Decimal("20500.00"),
        note="From CRA My Account",
    )
    planning.create_room(
        actor,
        kind=RoomKind.RRSP,
        year=year,
        room=Decimal("4120.00"),
        note="From last year's notice of assessment",
    )


def write_samples(seeded, folder):
    """Writes the current month's sample statements into `folder`. Returns the paths."""
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for statement in seeded.samples:
        path = folder / statement.filename
        path.write_bytes(statement.render())
        paths.append(path)
    return paths
