"""The DEBUG-only demo user (`manage.py seed_demo`, apps/core/demo/): the fake statements read
back through the real parsers for any day of the year, and the command builds the whole demo
through the app's services without touching anyone else."""

import io
import re
from datetime import date, timedelta

import pytest
from allauth.account.models import EmailAddress
from django.core.management import CommandError, call_command
from django.utils import timezone

from apps.banking.models import Account, HoldingSnapshot
from apps.budgets.models import Budget, RolloverEntry, SinkingFund
from apps.core.audit import Actor
from apps.core.demo import guard, seed, statements
from apps.core.demo.statements import ACCOUNTS, Story
from apps.imports import parsers
from apps.imports import services as imports
from apps.imports.models import BatchStatus, ImportBatch, ImportRow
from apps.insights.cards import insights_for
from apps.planning.models import ContributionRoom, IncomePeriod, Term, Trip
from apps.transactions.models import Category, MerchantLabel, MerchantRule, Transaction
from apps.users.models import User

# Every term boundary, month ends, a leap day and the first of a month.
TODAYS = [
    date(2026, 12, 4),
    date(2027, 1, 1),
    date(2027, 1, 2),
    date(2026, 4, 30),
    date(2026, 5, 1),
    date(2026, 8, 31),
    date(2026, 9, 3),
    date(2028, 2, 29),
    date(2027, 3, 15),
]
LONG_DIGITS = re.compile(r"\d{5,}")


# --- The statements (no database) ---


@pytest.mark.parametrize("today", TODAYS, ids=str)
def test_the_story_stays_plausible_on_any_day(today):
    story = Story(today)
    assert story.rows
    assert all(story.start <= row.day < today for row in story.rows)
    # No digit run that could pass for an account or card number.
    assert not [row.description for row in story.rows if LONG_DIGITS.search(row.description)]
    # The terms are back to back and hold every day of the history.
    assert story.earlier.end + timedelta(days=1) == story.coop.start
    assert story.coop.end + timedelta(days=1) == story.school.start
    assert story.earlier.start <= story.start and story.school.holds(today)
    assert story.trip.start >= story.start and story.trip.end < today
    for spec in ACCOUNTS:
        if spec.key in ("tfsa", "visa"):
            continue
        day = story.start
        while day < today:
            assert story.balance(spec.key, day) >= 0, (spec.key, day)
            day += timedelta(days=1)
    assert story.balance("tfsa", today) > 0


@pytest.mark.parametrize("today", TODAYS, ids=str)
def test_every_statement_reads_back_through_its_layout(today):
    story = Story(today)
    layouts = {
        "chequing": "bmo_bank",
        "visa": "cibc_credit_card",
        "cash": "wealthsimple_cash",
        "usd": "bmo_bank",
        "tfsa": "wealthsimple_investment",
    }
    seen = set()
    for month in story.months():
        for statement in story.statements(month):
            result = parsers.parse(statement.render(), debt=statement.account.type == "credit_card")
            expected = layouts[statement.account.key]
            if statement.pdf:
                expected = "wealthsimple_pdf"
            assert result.layout.name == expected
            assert [(row.date, row.amount) for row in result.rows] == [
                (row.day, row.amount) for row in statement.imported_rows
            ]
            seen.add(statement.account.key)
    assert seen >= {"chequing", "visa", "cash", "tfsa", "usd"}


def test_the_current_month_overlaps_the_last_and_samples_one_pdf():
    story = Story(date(2026, 12, 20))
    current = story.statements(date(2026, 12, 1))
    samples = [statement for statement in current if statement.sample]
    assert {s.account.key for s in samples} == set(statements.SAMPLE_ACCOUNTS)
    assert [s.filename for s in samples if s.pdf] == ["wealthsimple-cash-2026-12.pdf"]
    assert all(s.first == date(2026, 11, 28) and s.last == date(2026, 12, 19) for s in samples)


def test_the_same_day_gives_the_same_files():
    first, second = Story(date(2026, 12, 4)), Story(date(2026, 12, 4))
    month = date(2026, 11, 1)
    assert [s.render() for s in first.statements(month)] == [
        s.render() for s in second.statements(month)
    ]


# --- The command ---


@pytest.fixture
def debug(settings, valet_down):
    settings.DEBUG = True


def run(*args):
    out = io.StringIO()
    call_command("seed_demo", *args, stdout=out)
    return out.getvalue()


def test_refuses_without_debug(db, settings, tmp_path):
    settings.DEBUG = False
    with pytest.raises(CommandError, match="DEBUG"):
        run("--samples", str(tmp_path))
    assert not User.objects.filter(email=seed.DEMO_EMAIL).exists()
    assert not list(tmp_path.iterdir())


def test_refuses_on_vercel_even_with_debug(db, debug, monkeypatch, tmp_path):
    monkeypatch.setenv("VERCEL", "1")
    with pytest.raises(CommandError, match="Vercel"):
        run("--samples", str(tmp_path))
    assert not User.objects.filter(email=seed.DEMO_EMAIL).exists()


@pytest.mark.parametrize(
    "database, allowed",
    [
        ({"ENGINE": "django.db.backends.sqlite3", "NAME": "db.sqlite3"}, True),
        ({"ENGINE": "django.db.backends.postgresql", "HOST": "localhost"}, True),
        ({"ENGINE": "django.db.backends.postgresql", "HOST": "127.0.0.1"}, True),
        # A shell with DATABASE_URL pointing at Neon: never.
        (
            {"ENGINE": "django.db.backends.postgresql", "HOST": "ep-x-pooler.aws.neon.tech"},
            False,
        ),
    ],
)
def test_only_a_local_database_is_allowed(settings, monkeypatch, database, allowed):
    monkeypatch.delenv("VERCEL", raising=False)
    settings.DEBUG = True
    problem = guard.database_problem(database)
    assert (problem == "") is allowed
    if not allowed:
        assert "local database" in problem and "DATABASE_URL" in problem


def test_seeds_the_demo_through_the_app(db, debug, alice, tmp_path):
    alice_categories = Category.objects.filter(user=alice).count()
    output = run("--samples", str(tmp_path))
    user = User.objects.get(email=seed.DEMO_EMAIL)
    assert seed.DEMO_PASSWORD in output
    assert user.check_password(seed.DEMO_PASSWORD) and user.is_active
    assert EmailAddress.objects.get(user=user).verified

    accounts = Account.objects.filter(user=user)
    assert {a.currency for a in accounts} == {"CAD", "USD"}
    assert {a.type for a in accounts} >= {"chequing", "credit_card", "savings", "tfsa"}
    # Every row came through the import pipeline, CSV and PDF, and every file was confirmed.
    batches = ImportBatch.objects.filter(user=user)
    assert set(batches.values_list("status", flat=True)) == {BatchStatus.COMMITTED}
    assert "wealthsimple_pdf" in set(batches.values_list("parser", flat=True))
    assert not ImportRow.objects.filter(user=user).exists()
    transactions = Transaction.objects.filter(user=user)
    assert transactions.count() > 200
    assert not transactions.filter(import_batch__isnull=True).exists()
    assert transactions.filter(transfer_pair__isnull=False).exists()
    # The review's picks taught rules; the landlord's e-transfers are labelled Rent.
    rule = MerchantRule.objects.get(user=user, merchant_key="tim hortons")
    assert rule.category.name == "Coffee" and rule.source == "learned"
    assert MerchantLabel.objects.get(user=user).label == "Rent"
    assert transactions.filter(merchant_name="Rent", category__name="Rent").count() >= 3

    budgets = Budget.objects.filter(user=user)
    assert set(budgets.values_list("period", flat=True)) == {"daily", "weekly", "monthly"}
    assert set(budgets.values_list("rollover_mode", flat=True)) == {
        "none",
        "carry_forward",
        "to_savings",
    }
    assert RolloverEntry.objects.filter(user=user).exists()
    funds = SinkingFund.objects.filter(user=user)
    assert funds.filter(kind="fund").count() == 3
    assert funds.get(kind="goal").account.name == "Wealthsimple Cash"
    assert set(Term.objects.filter(user=user).values_list("kind", flat=True)) == {"coop", "school"}
    assert {"coop", "side"} <= set(
        IncomePeriod.objects.filter(user=user).values_list("kind", flat=True)
    )
    assert Trip.objects.filter(user=user).exists()
    assert HoldingSnapshot.objects.filter(user=user, date=timezone.localdate()).count() >= 2
    assert ContributionRoom.objects.filter(user=user, kind="tfsa").exists()
    assert insights_for(user).cards

    assert sorted(path.name for path in tmp_path.iterdir()) == sorted(
        statement.filename
        for statement in Story(timezone.localdate()).statements(timezone.localdate().replace(day=1))
        if statement.sample
    )
    # Nobody else was touched.
    assert Category.objects.filter(user=alice).count() == alice_categories
    assert not Transaction.objects.filter(user=alice).exists()


def test_is_idempotent_and_reset_recreates_only_the_demo(db, debug, alice, tmp_path):
    run("--samples", str(tmp_path))
    first = User.objects.get(email=seed.DEMO_EMAIL)
    rows = Transaction.objects.filter(user=first).count()

    assert "already exists" in run("--samples", str(tmp_path))
    assert User.objects.get(email=seed.DEMO_EMAIL).pk == first.pk
    assert Transaction.objects.filter(user=first).count() == rows

    run("--reset", "--samples", str(tmp_path))
    second = User.objects.get(email=seed.DEMO_EMAIL)
    assert second.pk != first.pk
    assert Transaction.objects.filter(user=second).count() == rows
    assert User.objects.filter(pk=alice.pk).exists()
    assert not Transaction.objects.filter(user_id=first.pk).exists()


def test_held_back_samples_import_with_their_overlap_flagged(db, debug, tmp_path):
    run("--hold-back-samples", "--samples", str(tmp_path))
    user = User.objects.get(email=seed.DEMO_EMAIL)
    today = timezone.localdate()
    accounts = {account.name: account for account in Account.objects.filter(user=user)}
    held = [
        accounts[name]
        for name in ("BMO Student Chequing", "CIBC Student Visa", "Wealthsimple Cash")
    ]
    assert not ImportBatch.objects.filter(
        user=user, account__in=held, last_date__gte=today.replace(day=1)
    ).exists()

    # The video uploads the files into one review, as the upload page does.
    by_slug = {"bmo-chequing": held[0], "cibc-visa": held[1], "wealthsimple-cash": held[2]}
    group, rows = None, 0
    for path in sorted(tmp_path.iterdir()):
        account = next(acc for slug, acc in by_slug.items() if path.name.startswith(slug))
        batch = imports.create_batch(Actor.for_user(user), account, path.read_bytes(), group=group)
        group = batch.group
        rows += batch.row_count
    assert rows > 0
    assert group.batches.count() == len(list(tmp_path.iterdir()))
