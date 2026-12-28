"""Leak tests: fake statements (CSV and PDF) and Plaid payloads salted with banking identifiers
and personal details go through import, merchant cleanup, Plaid sync, every prompt builder and
the gateway down to the bytes each provider SDK would send. Nothing the scanner flags, and none
of the names or the street address, may reach a prompt (CLAUDE.md: "Never send banking
identifiers or statement files to the LLM"; decisions.md, "AI data rules wording").

Adding a prompt builder: put it in `apps/ai/prompt_data.py` (listed in `__all__`) and add a
case to BUILDER_CASES. Adding a function that calls `ai.gateway.call`: add a case to
GATEWAY_CALLER_CASES that runs it against the planted data. The two coverage tests at the
bottom fail until you do."""

import ast
import inspect
import json
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from unittest import mock

import pytest
from django import forms
from django.utils import timezone

from apps.ai import (
    apphelp,
    chat,
    gateway,
    prompt_data,
    proposals,
    refs,
    scanner,
    suggestions,
    toolsets,
)
from apps.ai.models import CallStatus, Conversation, LLMCallLog
from apps.ai.tests.conftest import (
    ANTHROPIC_KEY,
    CF_ACCOUNT,
    CF_TOKEN,
    GROQ_KEY,
    make_key,
    make_settings,
)
from apps.banking import services as banking
from apps.banking.models import (
    Account,
    BalanceSnapshot,
    HoldingSnapshot,
    InvestmentTransaction,
    Security,
)
from apps.budgets.models import Budget, FundAdjustment, FundKind, SinkingFund
from apps.budgets.periods import Period, Span
from apps.core.audit import Actor
from apps.core.timebudget import TimeBudget
from apps.imports import parsers
from apps.imports import services as imports
from apps.imports.models import ImportRow
from apps.insights import checkins, summaries
from apps.plaid_sync import services as plaid_services
from apps.plaid_sync import sync
from apps.plaid_sync.models import PlaidItem
from apps.plaid_sync.tests.conftest import make_credentials
from apps.planning import recurring
from apps.planning import services as planning_services
from apps.planning.models import ContributionRoom, IncomePeriod, RecurringExpense, Term, Trip
from apps.planning.scenarios import Kind, Lever
from apps.transactions import services as transactions
from apps.transactions.models import Category, CategoryKind, Transaction
from apps.users.services import set_fhsa_settings, set_term_mode

from . import statements

ROOT = Path(__file__).resolve().parents[2]


def without_call_ids(value):
    """The payload minus the providers' own tool call IDs (opaque tokens the scanner reads as
    API keys; the gateway leaves them out of its scan the same way): "tool_call_id" and
    "tool_use_id", and the "id" of a function call or tool_use block."""
    if isinstance(value, list):
        return [without_call_ids(item) for item in value]
    if not isinstance(value, dict):
        return value
    call = value.get("type") in ("function", "tool_use")
    return {
        key: without_call_ids(item)
        for key, item in value.items()
        if key not in ("tool_call_id", "tool_use_id") and not (call and key == "id")
    }


def problems(payload, allowed=()):
    """What in the payload must never reach a prompt: scanner kinds and canaries found.
    `allowed` holds typed text that may reach it (plan items' labels), left out of the
    canary search."""
    payload = without_call_ids(payload)
    text = json.dumps(payload, ensure_ascii=False, default=str).casefold()
    for typed in allowed:
        text = text.replace(typed.casefold(), "")
    found = scanner.kinds(payload)
    return found + [f"name/address: {canary}" for canary in statements.CANARIES if canary in text]


def assert_prompt_safe(payloads, allowed=()):
    flagged = [
        (payload, found) for payload in payloads for found in [problems(payload, allowed)] if found
    ]
    assert not flagged, "Sensitive text would reach a prompt:\n" + "\n".join(
        f"{found}: {payload}" for payload, found in flagged
    )


def import_statements(user, confirm=True):
    """Every fake statement into its own account; confirmed unless `confirm` is False."""
    actor = Actor.for_user(user)
    batches = []
    for name, data, kind in statements.statement_inputs():
        account = banking.create_account(actor, user=user, name=name, type=kind)
        batch = imports.create_batch(actor, account, data)
        if confirm:
            imports.confirm_group(actor, batch.group)
        batches.append(batch)
    return batches


def sync_plaid(user, fake_plaid):
    fake_plaid.info = statements.PLAID_INFO
    fake_plaid.accounts = list(statements.PLAID_ACCOUNTS)
    fake_plaid.sync_pages = statements.plaid_pages()
    item = PlaidItem.objects.create(
        user=user,
        credentials=make_credentials(user),
        item_id="item-leak",
        access_token=statements.ACCESS_TOKEN,
        institution_name="",
    )
    plaid_services.refresh_accounts(Actor.for_user(user), item)
    result = sync.sync_item(Actor.system(), item, TimeBudget(60))
    assert (result.error, result.added) == ("", len(statements.PLAID_TRANSACTIONS))
    return item


# A trip's name reaches the AI only through get_trips (your decision); everywhere else it's
# "1 trip", amounts and dates.
TRIP_NAME = "Visiting Mateo Okafor at 88 Larkspur Cres"


def plant_trip(user):
    """A trip over the planted rows' first weeks, so its expenses are one-offs that every
    average leaves out and says it left out."""
    first = transaction_days(user)[0]
    return planning_services.create_trip(
        Actor.for_user(user), name=TRIP_NAME, start_date=first, end_date=first + timedelta(days=60)
    )


@pytest.fixture
def planted(alice, fake_plaid):
    """Alice with every fake statement imported and confirmed, two more waiting for review,
    a Plaid item synced from the fake payloads, and a trip whose name carries canaries."""
    import_statements(alice)
    actor = Actor.for_user(alice)
    for name, data, kind in statements.statement_inputs():
        if name in ("bmo_bank.csv", "bmo_statement.pdf"):
            account = banking.create_account(actor, user=alice, name="Pending", type=kind)
            imports.create_batch(actor, account, data)
    sync_plaid(alice, fake_plaid)
    plant_trip(alice)
    return alice


# --- Prompt builders: every public function in apps/ai/prompt_data.py ---


def transaction_payloads(user):
    rows = [
        *Transaction.objects.for_user(user).select_related("category"),
        *ImportRow.objects.filter(user=user).select_related("category", "batch__account"),
    ]
    return [prompt_data.transaction(row) for row in rows]


def account_payloads(user):
    return [prompt_data.account(account) for account in Account.objects.for_user(user)]


def transaction_days(user):
    return sorted(set(Transaction.objects.for_user(user).values_list("date", flat=True)))


def every_span(user):
    """Each day, week and month holding a planted transaction."""
    return sorted(
        {Span.containing(period, day) for day in transaction_days(user) for period in Period},
        key=lambda span: (span.start, span.period),
    )


def with_budgets(user):
    """A monthly budget on every expense category (the planted data has none)."""
    for category in Category.objects.for_user(user).filter(kind=CategoryKind.EXPENSE):
        Budget.objects.get_or_create(
            user=user,
            category=category,
            defaults={"amount": "250.00", "start_date": transaction_days(user)[0]},
        )
    return user


# Plan items' labels the AI may see (your decision): only `plan_items` sends them.
PLAN_LABELS = ("Co-op at Jordan Quinlan's firm", "Rent to Priya Raman", "Jordan's PayPal plan")
# Builders that may send some typed text, and which.
ALLOWED_TEXT = {"plan_items": PLAN_LABELS, "trips": (TRIP_NAME,)}
# Typed text a chat turn may carry: the plan labels and trip names its tools send.
TYPED_NAMES = (*PLAN_LABELS, TRIP_NAME)


def with_plan(user):
    """Income periods and recurring expenses whose labels carry canaries (the plan and
    tightening builders send totals and category names only; plan_items sends the labels,
    except one holding an email, which the scanner flags)."""
    if IncomePeriod.objects.filter(user=user).exists():
        return user
    first = transaction_days(user)[0]
    IncomePeriod.objects.create(
        user=user,
        label="Co-op at Jordan Quinlan's firm",
        amount="10000.00",
        basis="gross",
        frequency="monthly",
        start_date=first,
        kind="coop",
    )
    RecurringExpense.objects.create(
        user=user,
        label="Phone, bills to jordan.quinlan@example.com",
        amount="45.00",
        frequency="monthly",
        start_date=first,
    )
    RecurringExpense.objects.create(
        user=user,
        label="Rent to Priya Raman",
        amount="795.00",
        frequency="monthly",
        start_date=first,
        category=Category.objects.for_user(user).filter(kind=CategoryKind.EXPENSE).first(),
    )
    return user


def with_terms(user):
    """Term mode on, and a co-op term then a school term over the planted days, with canaries in
    their names and the plan's items linked (the terms builder sends kinds, dates and totals
    only). The school term starts after the last planted day, so its savings come from the
    runway."""
    with_full_month(with_plan(user))
    set_term_mode(Actor.for_user(user), True)
    if Term.objects.filter(user=user).exists():
        return user
    days = transaction_days(user)
    coop = Term.objects.create(
        user=user,
        kind="coop",
        name="Co-op at Jordan Quinlan's firm",
        start_date=days[0],
        end_date=days[-1] + timedelta(days=30),
    )
    Term.objects.create(
        user=user,
        kind="school",
        name="Living with Priya Raman, 4519 0300 1234 5678",
        start_date=days[-1] + timedelta(days=31),
        end_date=days[-1] + timedelta(days=150),
    )
    IncomePeriod.objects.filter(user=user).update(term=coop)
    RecurringExpense.objects.filter(user=user).update(term=coop)
    return user


def with_funds(user):
    """Sinking funds and goals whose names carry canaries and digits: a manual fund with an
    adjustment, two funds and a goal linked to one planted account, and a manual goal (the
    goals and funds builder sends kinds, opaque goal refs, amounts, dates and states only,
    never a goal's, fund's or account's name)."""
    if SinkingFund.objects.filter(user=user).exists():
        return user
    days = transaction_days(user)
    trip = SinkingFund.objects.create(
        user=user,
        name="Trip with Priya Raman 4519 0300 1234 5678",
        target_amount="3000.00",
        start_date=days[0],
        target_date=days[-1] + timedelta(days=200),
        starting_amount="250.00",
    )
    FundAdjustment.objects.create(user=user, fund=trip, date=days[0], amount="100.00")
    account = Account.objects.for_user(user).filter(type="chequing").first()
    for name, frequency in (("Jordan Quinlan's laptop", "once"), ("Tuition 1234567", "yearly")):
        SinkingFund.objects.create(
            user=user,
            name=name,
            target_amount="1500.00",
            start_date=days[0],
            target_date=days[-1] + timedelta(days=90),
            frequency=frequency,
            account=account,
        )
    for name, linked in (("Priya Raman's car 4519 0300 1234 5678", account), ("Wedding", None)):
        SinkingFund.objects.create(
            user=user,
            kind=FundKind.GOAL,
            name=name,
            target_amount="10000.00",
            start_date=days[0],
            target_date=days[-1] + timedelta(days=120),
            account=linked,
            starting_amount="400.00",
        )
    return user


def with_subscriptions(user):
    """Monthly charges ending on the last planted day (a subscription with a price rise and
    two person-to-person processors' rows whose merchants carry a handle), plus confirmed
    subscriptions whose labels and typed merchants carry canaries and digits: the builder sends
    only cleaned merchant names of charges (a processor's name alone), never labels."""
    if RecurringExpense.objects.filter(user=user, is_subscription=True).exists():
        return user
    last = transaction_days(user)[-1]
    where = Account.objects.for_user(user).filter(type="chequing").first()
    subs = Category.objects.for_user(user).get(name="Subscriptions")
    for n in range(3):
        day = recurring.months_before(last, n)
        for merchant, raw, amount, category in (
            ("Netflix", "NETFLIX.COM", "-18.99" if n == 0 else "-16.99", subs),
            ("Paypal Jquinlan", "PAYPAL *JQUINLAN 4029357733", "-25.00", None),
            ("Venmo Priya Raman", "VENMO *PRIYA RAMAN", "-40.00", None),
        ):
            Transaction.objects.create(
                user=user,
                account=where,
                date=day,
                amount=amount,
                currency=where.currency,
                merchant_name=merchant,
                raw_description=raw,
                category=category,
                kind="expense",
            )
    for label, merchant in (
        ("Gym with Priya Raman 4519 0300 1234 5678", "Jordan Quinlan"),
        ("Jordan's PayPal plan", "Paypal Jquinlan"),
    ):
        RecurringExpense.objects.create(
            user=user,
            label=label,
            merchant=merchant,
            amount="25.00",
            start_date=recurring.months_before(last, 6),
            is_subscription=True,
        )
    return user


def with_contributions(user):
    """TFSA, FHSA and RRSP accounts whose names carry canaries and digits, contributions and
    withdrawals whose bank text carries them too, CRA room with a canary note and the FHSA
    settings: the room builder sends totals, years and warnings only."""
    if ContributionRoom.objects.filter(user=user).exists():
        return user
    last = transaction_days(user)[-1]
    set_fhsa_settings(Actor.for_user(user), opened_year=last.year - 1, contributed_before="1500.00")
    for kind, amounts in (
        ("tfsa", ("6900.00", "-250.00")),
        ("fhsa", ("4000.00",)),
        ("rrsp", ("3000.00", "2600.00")),
    ):
        where = Account.objects.create(
            user=user, name=f"Jordan Quinlan {kind} 4519 0300 1234 5678", type=kind
        )
        for amount in amounts:
            Transaction.objects.create(
                user=user,
                account=where,
                date=last,
                amount=amount,
                currency="CAD",
                merchant_name="E-transfer (received)",
                raw_description="E-TRANSFER PRIYA RAMAN 4519030012345678",
                kind="income",
            )
        ContributionRoom.objects.create(
            user=user,
            kind=kind,
            year=last.year,
            room="7000.00" if kind != "rrsp" else "1000.00",
            note="NOA for Jordan Quinlan, 88 Larkspur Cres",
        )
    return user


def with_full_month(user):
    """Spending on the first and last day of the month before the planted rows, so the runway
    has a full month to average and sends its whole projection."""
    month = Span.containing(Period.MONTHLY, transaction_days(user)[0]).previous()
    where = Account.objects.for_user(user).filter(type="chequing").first()
    category = Category.objects.for_user(user).filter(kind=CategoryKind.EXPENSE).first()
    for day in (month.start, month.end):
        Transaction.objects.get_or_create(
            user=user,
            account=where,
            date=day,
            merchant_name="Grocer",
            defaults={
                "amount": "-400.00",
                "currency": where.currency,
                "category": category,
                "kind": "expense",
            },
        )
    return user


def with_holdings(user):
    """A holding whose security's name and ticker carry a canary and digits: the holdings
    builder must send its type and value only."""
    account = Account.objects.for_user(user).filter(type="tfsa").first() or Account.objects.create(
        user=user, name="Jordan's TFSA", type="tfsa"
    )
    security, _ = Security.objects.get_or_create(
        user=user,
        plaid_security_id="sec-leak",
        defaults={"name": "Jordan Quinlan Larkspur Fund", "ticker": "JQ1234567", "type": "etf"},
    )
    HoldingSnapshot.objects.get_or_create(
        user=user,
        account=account,
        date=transaction_days(user)[-1],
        security=security,
        defaults={"quantity": "3", "value": "1500.00", "currency": "CAD"},
    )
    return user


def with_investment_activity(user):
    """Investment accounts whose names carry canaries and digits, with balances, a ledger whose
    descriptions and security carry them too (a deposit, a dividend, a fee and shares moved in
    without a price, which adds a note), and a balance-only non-registered account (no
    return): the returns builder sends types, amounts, dates and its own notes only."""
    if InvestmentTransaction.objects.filter(user=user, plaid_investment_transaction_id="leak-1"):
        return user
    days = transaction_days(user)
    first, last = days[0] - timedelta(days=400), days[-1]
    tfsa = Account.objects.create(
        user=user, name="Jordan Quinlan Wealthsimple TFSA 4519 0300 1234 5678", type="tfsa"
    )
    security, _ = Security.objects.get_or_create(
        user=user,
        plaid_security_id="sec-leak-returns",
        defaults={"name": "Priya Raman Larkspur Trust", "ticker": "PR4519", "type": "equity"},
    )
    for day, amount in ((first, "2000.00"), (last, "2600.00")):
        BalanceSnapshot.objects.create(
            user=user, account=tfsa, date=day, balance=amount, currency="CAD"
        )
    for index, (kind, subtype, amount, extra) in enumerate(
        (
            ("cash", "deposit", "300.00", {}),
            ("cash", "dividend", "12.34", {"security": security}),
            ("fee", "account fee", "-4.99", {}),
            ("transfer", "transfer", "0", {"security": security, "quantity": "3"}),
        ),
        start=1,
    ):
        InvestmentTransaction.objects.create(
            user=user,
            account=tfsa,
            plaid_investment_transaction_id=f"leak-{index}",
            date=last - timedelta(days=index),
            type=kind,
            subtype=subtype,
            amount=amount,
            currency="CAD",
            description="Jordan Quinlan 88 Larkspur Cres 4519030012345678",
            **extra,
        )
    taxable = Account.objects.create(
        user=user, name="Priya Raman Questrade 4519 0300", type="non_registered"
    )
    BalanceSnapshot.objects.create(
        user=user, account=taxable, date=last, balance="900.00", currency="CAD"
    )
    return user


def search_payloads(user):
    days = transaction_days(user)
    payloads = [
        prompt_data.transaction_search(user, span.start, span.end, limit=50)
        for span in every_span(user)
        if span.period == Period.MONTHLY
    ]
    for category in Category.objects.for_user(user):
        payloads.append(prompt_data.transaction_search(user, days[0], days[-1], category.name))
    for kind in ("expense", "income", "transfer"):
        payloads.append(prompt_data.transaction_search(user, days[0], days[-1], kind=kind))
    for merchant in ("paypal", "venmo", "wise", "cash", "e-transfer", "quinlan"):
        payloads.append(prompt_data.transaction_search(user, days[0], days[-1], merchant=merchant))
    payloads.append(prompt_data.transaction_search(user, days[0], days[-1], "No such category"))
    return payloads


# Builder name -> a function returning every payload that builder makes from a user's data.
def scenario_payloads(user):
    """Every kind of scenario change over the planted data, cancelling the canary-labelled
    rent and changing the canary-labelled co-op pay: the scenario builder sends category
    names, amounts and dates only, never an expense's or income period's label."""
    with_full_month(with_budgets(with_plan(with_subscriptions(user))))
    day = transaction_days(user)[-1]
    first = Span.containing(Period.MONTHLY, day).next().start
    tops = list(
        Category.objects.for_user(user)
        .filter(kind=CategoryKind.EXPENSE, parent=None, archived=False)
        .order_by("name")
    )
    expense = RecurringExpense.objects.for_user(user).order_by("created_at").first()
    income = IncomePeriod.objects.for_user(user).order_by("created_at").first()
    levers = [
        Lever(Kind.HABIT, category=tops[0], times=Decimal("3"), cost=Decimal("12.00")),
        Lever(Kind.SET, category=tops[1], amount=Decimal("50.00"), per="week"),
        Lever(Kind.CUT, category=tops[2], percent=Decimal("20")),
        Lever(Kind.ADD_EXPENSE, amount=Decimal("40.00"), frequency="monthly", category=tops[3]),
        Lever(Kind.ONE_OFF, amount=Decimal("900.00"), start=first),
        Lever(Kind.CANCEL_EXPENSE, expense=expense),
        Lever(Kind.ADD_INCOME, amount=Decimal("300.00"), basis="gross", frequency="biweekly"),
        Lever(Kind.CHANGE_INCOME, income=income, amount=Decimal("11000.00"), start=first),
    ]
    payloads = [prompt_data.scenario(user, day, levers, months) for months in (3, 12)]
    assert "error" not in payloads[0], payloads[0]
    assert payloads[0]["extra_saved_vs_recent_spending_cad"] is not None
    defaults = [
        Lever(Kind.HABIT, category=category, times=Decimal("2")) for category in tops[:4]
    ] + [Lever(Kind.CHANGE_INCOME, start=first, end=first + timedelta(days=40))]
    payloads.append(prompt_data.scenario(user, day, defaults, 6))
    payloads.append(prompt_data.scenario(user, day, [], 6))  # the error answer
    return payloads


def with_reconnect(user):
    """The planted Plaid item needing a fresh login, its institution named with a canary and
    digits: the reconnect card names it, the check-in's AI never sees it."""
    PlaidItem.objects.filter(user=user).update(
        status="login_required", institution_name="Larkspur Credit Union 1234567"
    )
    return user


def checkin_numbers(user):
    """A weekly check-in's numbers for the first and the last three weeks holding planted
    rows, with budgets, the plan, funds and goals, subscriptions, contribution room and a bank
    to reconnect, so every kind of insight card can come up (their texts name merchants,
    labels, goals and the bank)."""
    with_reconnect(
        with_contributions(with_subscriptions(with_funds(with_plan(with_budgets(user)))))
    )
    weeks = sorted(
        {Span.containing(Period.WEEKLY, day) for day in transaction_days(user)},
        key=lambda span: span.start,
    )
    return [
        checkins.numbers(user, week, week.end + timedelta(days=1))
        for week in weeks[:1] + weeks[-3:]
    ]


def checkin_payloads(user):
    return [prompt_data.checkin(numbers) for numbers in checkin_numbers(user)]


def summary_numbers(user):
    """A monthly summary's numbers for every month holding planted rows, with the same
    budgets, plan, funds and goals, subscriptions and contribution room (their names reach
    the summary for the user's eyes only), each as written on the 1st of the month after."""
    with_contributions(with_subscriptions(with_funds(with_plan(with_budgets(user)))))
    months = sorted(
        {Span.containing(Period.MONTHLY, day) for day in transaction_days(user)},
        key=lambda span: span.start,
    )
    return [summaries.numbers(user, month, month.end + timedelta(days=1)) for month in months]


def summary_payloads(user):
    return [prompt_data.monthly_summary(numbers) for numbers in summary_numbers(user)]


def write_every_checkin(user, wire):
    """The AI call for each of those weeks' check-ins and each month's summary."""
    for numbers in checkin_numbers(user):
        checkins.ai_text(user, numbers, TimeBudget(60))
    for numbers in summary_numbers(user):
        summaries.ai_text(user, numbers, TimeBudget(60))


def returns_payloads(user):
    """Before and after the planted investment activity, which must give a return with notes
    and an account without one, so every part of the result is checked."""
    before = prompt_data.investment_returns(user)
    after = prompt_data.investment_returns(with_investment_activity(with_holdings(user)))
    assert after["total"] is not None, after
    assert any("notes" in row for row in after["accounts"]), after
    assert any("no_return_because" in row for row in after["accounts"]), after
    return [before, after]


BUILDER_CASES = {
    "transaction": transaction_payloads,
    "account": account_payloads,
    "accounts_overview": lambda user: [
        prompt_data.accounts_overview(user, day, called)
        for day in transaction_days(user)[-1:]
        for called in ("", "BMO", "CIBC", "chequing", "savings", "Zenith")
    ],
    "app_help": lambda user: [prompt_data.app_help(topic) for topic in apphelp.TOPICS.values()],
    "spending": lambda user: [
        prompt_data.spending(with_budgets(user), span, names, span.start)
        for span in every_span(user)
        for names in ((), ("Dining", "Groceries", "Nope"))
    ],
    "safe_to_spend": lambda user: [
        prompt_data.safe_to_spend(with_funds(with_plan(with_budgets(user))), day, price)
        for day in transaction_days(user)[::7] + transaction_days(user)[-1:]
        for price in (None, Decimal("5"), Decimal("100000"))
    ],
    "budgets": lambda user: [
        prompt_data.budgets(with_budgets(user), span) for span in every_span(user)
    ],
    "income_expenses": lambda user: [
        prompt_data.income_expenses(user, Span.containing(Period.MONTHLY, day), 12)
        for day in transaction_days(user)[-1:]
    ],
    "holdings": lambda user: [
        prompt_data.holdings(with_holdings(user), day) for day in transaction_days(user)[-1:]
    ],
    "transaction_search": search_payloads,
    "investment_returns": returns_payloads,
    "week_tightening": lambda user: [
        prompt_data.week_tightening(with_plan(with_budgets(user)), day)
        for day in transaction_days(user)
    ],
    "runway": lambda user: [
        prompt_data.runway(with_full_month(with_holdings(with_plan(user))), day, months)
        for day in transaction_days(user)[-1:]
        for months in (3, 12)
    ],
    "scenario": scenario_payloads,
    "terms": lambda user: [
        prompt_data.terms(with_terms(user), day)
        for day in transaction_days(user)[::7] + transaction_days(user)[-1:]
    ],
    "goals_and_funds": lambda user: [
        prompt_data.goals_and_funds(with_funds(user), day)
        for day in transaction_days(user)[::7] + transaction_days(user)[-1:]
    ],
    "plan_items": lambda user: [
        prompt_data.plan_items(with_plan(user), day)
        for day in transaction_days(user)[::7] + transaction_days(user)[-1:]
    ],
    "categories": lambda user: [prompt_data.categories(user)],
    "trips": lambda user: [
        prompt_data.trips(user, day)
        for day in transaction_days(user)[::7] + transaction_days(user)[-1:]
    ],
    "subscriptions": lambda user: [
        prompt_data.subscriptions(with_subscriptions(user), day)
        for day in transaction_days(user)[-1:] + transaction_days(user)[:1]
    ],
    "contribution_room": lambda user: [
        prompt_data.contribution_room(with_contributions(user), day, year)
        for day in transaction_days(user)[-1:]
        for year in (None, day.year - 1, day.year + 1)
    ],
    "financial_profile": lambda user: [
        prompt_data.financial_profile(with_holdings(with_budgets(user)), day)
        for day in transaction_days(user)[-1:]
    ],
    "checkin": checkin_payloads,
    "monthly_summary": summary_payloads,
}


def sent_rows(prompt):
    """A suggestion prompt's compact rows as dicts (column name -> value)."""
    return [dict(zip(prompt["columns"], row, strict=True)) for row in prompt.get("rows", [])]


def offered_names(prompt):
    """The rows a prompt asks a tidier name for: the combined call's `rename` ids, or the
    separate names call's [id, merchant] pairs."""
    if "merchants" in prompt:
        return [{"id": i, "merchant": m} for i, m in prompt["merchants"]]
    rename = set(prompt.get("rename", []))
    return [row for row in sent_rows(prompt) if row["id"] in rename]


def every_row(user):
    return [
        *Transaction.objects.for_user(user).select_related("category"),
        *ImportRow.objects.filter(user=user).select_related("category", "batch__account"),
    ]


def ask_about_every_row(user, ask):
    """Runs one of the suggestion calls over every planted row, a batch at a time. The wire's
    canned answer doesn't fit the schema, which is fine: what was sent is what's checked."""
    context = suggestions._Context(user)
    rows = every_row(user)
    for start in range(0, len(rows), suggestions.BATCH_SIZE):
        try:
            ask(context, rows[start : start + suggestions.BATCH_SIZE], TimeBudget(60))
        except gateway.InvalidOutput:
            pass


def every_tool_call(user):
    """One round of chat tool calls that, together, read everything the tools can show for
    the planted user."""
    days = transaction_days(user)
    calls = [("get_accounts", {"account": said}) for said in ("BMO", "chequing", "Zenith")]
    calls += [("get_accounts", {}), ("get_holdings", {}), ("get_investment_returns", {})]
    calls += [("get_app_help", {"topic": key}) for key in apphelp.TOPICS]
    for span in every_span(user):
        for name in ("get_spending", "get_budgets"):
            calls.append((name, {"period": span.period, "date": span.start.isoformat()}))
    calls.append(("get_income_expenses", {"months": 12, "end_month": days[-1].strftime("%Y-%m")}))
    calls.append(
        (
            "get_income_expenses",
            {"months": 6, "end_month": days[-1].strftime("%Y-%m"), "include_one_offs": True},
        )
    )
    calls.append(("get_safe_to_spend", {}))
    calls.append(("get_safe_to_spend", {"price": "$300"}))
    calls.append(
        (
            "get_spending",
            {"period": "monthly", "since": days[0].isoformat(), "categories": ["Dining"]},
        )
    )
    calls.append(("get_week_tightening", {}))
    calls.append(("get_week_tightening", {"include_one_offs": True}))
    calls.append(("get_runway", {}))
    calls.append(("get_runway", {"months": 12, "include_one_offs": True}))
    calls.append(("get_terms", {}))
    calls.append(("get_terms", {"include_one_offs": True}))
    calls.append(("get_goals_and_funds", {}))
    calls.append(("get_plan_items", {}))
    calls.append(("get_categories", {}))
    calls.append(("get_subscriptions", {}))
    calls.append(("get_contribution_room", {}))
    calls.append(
        (
            "get_scenario",
            {
                "changes": [
                    {"type": "habit", "category": "Dining", "times_per_week": 3},
                    {"type": "cut_category", "category": "Groceries", "percent": 25},
                    {"type": "one_off", "amount": "800", "date": days[-1].isoformat()},
                    {"type": "add_income", "amount": "500", "basis": "gross"},
                    {"type": "pause_income", "end": (days[-1] + timedelta(days=90)).isoformat()},
                ]
            },
        )
    )
    calls.append(
        (
            "get_scenario",
            {
                "months": 12,
                "include_one_offs": True,
                "changes": [{"type": "add_expense", "amount": "9"}],
            },
        )
    )
    calls.append(("get_scenario", {"changes": [{"type": "cancel_subscription", "merchant": "x"}]}))
    calls.append(("get_scenario", {"changes": [{"type": "set_category", "category": "Nope"}]}))
    calls.append(("get_contribution_room", {"year": days[-1].year - 1}))
    for span in every_span(user):
        if span.period == Period.MONTHLY:
            calls.append(
                (
                    "find_transactions",
                    {"start": span.start.isoformat(), "end": span.end.isoformat(), "limit": 50},
                )
            )
    # (The model's own arguments go back on the wire with its tool calls, so they hold no
    # canary here; the transaction_search builder case searches for one.)
    for merchant in ("paypal", "venmo", "wise", "cash"):
        calls.append(("find_transactions", {"start": days[0].isoformat(), "merchant": merchant}))
    calls.append(("find_transactions", {"category": "Nope", "start": "bad date"}))
    # Propose tools answer with a Python preview, or an error listing the category names.
    calls.append(
        ("set_category_budget", {"category": "Dining", "amount": "250", "period": "weekly"})
    )
    calls.append(("set_category_budget", {"category": "Nope", "amount": "1", "period": "daily"}))
    calls.append(
        ("add_goal", {"name": "Car", "target_amount": "10000", "target_date": "2099-08-31"})
    )
    for goal in SinkingFund.objects.for_user(user).filter(kind=FundKind.GOAL):
        ref = refs.ref(goal)
        calls.append(("update_goal", {"ref": ref, "target_date": "2099-12-31"}))
    calls.append(("update_goal", {"ref": "goal-nope", "target_amount": "5"}))
    # The planning kinds: changes and ends by ref (their summaries name refs, never labels or
    # term names), detected charges, terms, term mode, tuition, room (its note never shown)
    # and the FHSA details; and calls that error.
    later = (days[-1] + timedelta(days=40)).isoformat()
    for item in [*IncomePeriod.objects.for_user(user), *RecurringExpense.objects.for_user(user)]:
        ref = refs.ref(item)
        calls.append(("update_plan_item", {"ref": ref, "amount": "123.45", "from_date": later}))
        calls.append(("end_plan_item", {"ref": ref, "end_date": later}))
    calls.append(("update_plan_item", {"ref": "exp-nope", "amount": "5"}))
    calls.append(("end_plan_item", {"ref": "inc-nope", "end_date": "bad date"}))
    for candidate in recurring.audit(user, days[-1]).candidates:
        calls.append(
            ("add_detected_expense", {"ref": refs.detected_ref(user, candidate.merchant_key)})
        )
    calls.append(("add_detected_expense", {"ref": "det-nope"}))
    for term in Term.objects.for_user(user):
        calls.append(("update_term", {"ref": refs.ref(term), "end_date": later}))
    calls.append(("update_term", {"ref": "term-nope", "name": "x"}))
    calls.append(
        (
            "add_term",
            {
                "kind": "school",
                "name": "Fall term",
                "start_date": "2099-09-02",
                "end_date": "2099-12-19",
                "pay": "400",
                "rent": "900",
                "tuition": "4000",
            },
        )
    )
    calls.append(("set_term_mode", {"on": False}))
    calls.append(("set_term_mode", {"on": True}))
    calls.append(("set_tuition_year", {"year": days[-1].year, "tuition": "6800"}))
    for row in ContributionRoom.objects.for_user(user):
        calls.append(("set_contribution_room", {"kind": row.kind, "year": row.year, "room": "1"}))
    calls.append(("set_contribution_room", {"kind": "fhsa", "year": 2022, "room": "1"}))
    calls.append(("set_fhsa_details", {"opened_year": 2024, "contributed_before": "100"}))
    calls.append(("set_fhsa_details", {}))
    # The money-side kinds: manual accounts by ref (summaries and previews never name a stored
    # account), categories, recategorizing and labelling found rows (merchants as
    # find_transactions sends them, never a person's name), sinking funds; and calls that error.
    calls.append(("add_account", {"name": "Spending", "type": "chequing", "opening_balance": "5"}))
    calls.append(
        ("add_account", {"name": "Visa", "type": "credit_card", "opening_balance": "lots"})
    )
    manual = Account.objects.for_user(user).filter(source="manual", archived=False)
    for account in manual:
        ref = refs.ref(account)
        calls.append(("update_account", {"account": ref, "name": "Renamed", "type": "savings"}))
        calls.append(("end_account", {"account": ref}))
        calls.append(("set_account_balance", {"account": ref, "balance": "10.00"}))
    calls.append(("update_account", {"account": "acct-nope", "include_in_net_worth": False}))
    calls.append(("set_account_balance", {"account": "acct-nope", "balance": "x"}))
    calls.append(("add_category", {"name": "Coffee"}))
    calls.append(("add_category", {"name": "Dining"}))
    for found in Category.objects.for_user(user).filter(archived=False)[:3]:
        calls.append(("update_category", {"ref": refs.ref(found), "name": f"{found.name} 2"}))
        calls.append(("end_category", {"ref": refs.ref(found)}))
    calls.append(("end_category", {"ref": "cat-nope"}))
    for account in manual:
        cash = {"direction": "spent", "amount": "12.50", "merchant": "Lunch"}
        # By ref, and by the user's words that fit one, several or none: no name comes back.
        for said in (refs.ref(account), account.get_type_display(), "BMO", "Zenith", "cash"):
            calls.append(("add_transaction", {**cash, "account": said}))
            calls.append(("set_account_balance", {"account": said, "balance": "10.00"}))
    calls.append(("add_transaction", {"direction": "spent", "amount": "4", "merchant": "Coffee"}))
    calls.append(("add_transaction", {"direction": "spent", "amount": "x", "merchant": "Coffee"}))
    rows = list(Transaction.objects.for_user(user).order_by("date"))
    calls.append(
        (
            "set_transaction_category",
            {"refs": [refs.ref(row) for row in rows[:40]], "category": "Dining"},
        )
    )
    calls.append(
        (
            "set_transaction_category",
            {"refs": [refs.ref(rows[-1])], "category": "Groceries", "include_similar": True},
        )
    )
    calls.append(("set_transaction_category", {"refs": ["txn-nope"], "category": "Nope"}))
    # Transfers between their accounts: whichever accounts the user's words fit, the preview the
    # model gets has a count, never a name; and words that fit none.
    calls.append(("set_own_account_matches", {"from_account": "chequing"}))
    calls.append(("set_own_account_matches", {}))
    calls.append(("set_own_account_matches", {"to_account": "Nope"}))
    calls.append(("set_own_account_matches", {"amount": "0.37", "date": days[0].isoformat()}))
    calls.append(("find_transactions", {"start": days[0].isoformat(), "account": "chequing"}))
    calls.append(("find_transactions", {"account": "Nope"}))
    for row in rows:
        if row.counterparty_hash:
            calls.append(("set_merchant_label", {"ref": refs.ref(row), "label": "Rent"}))
    calls.append(("set_merchant_label", {"ref": refs.ref(rows[0]), "label": "Rent"}))
    calls.append(
        ("add_fund", {"name": "Gifts", "target_amount": "500", "target_date": "2099-12-15"})
    )
    for fund in SinkingFund.objects.for_user(user).filter(kind=FundKind.FUND, archived=False):
        calls.append(("update_goal", {"ref": refs.ref(fund), "target_amount": "123.00"}))
    # Trips and one-offs: trips by ref (summaries and previews never name a stored trip, and a
    # one-off's reason is "trip", never "In trip: <name>"); and calls that error.
    calls.append(("get_trips", {}))
    calls.append(
        ("add_trip", {"name": "Lisbon", "start_date": "2099-06-01", "end_date": "2099-06-09"})
    )
    calls.append(
        ("add_trip", {"name": "Long", "start_date": "2099-01-01", "end_date": "2099-12-31"})
    )
    for trip in Trip.objects.for_user(user):
        calls.append(("update_trip", {"ref": refs.ref(trip), "end_date": later}))
    calls.append(("update_trip", {"ref": "trip-nope", "name": "x"}))
    expenses = [row for row in rows if row.amount < 0 and row.kind == "expense"]
    calls.append(
        ("set_transaction_one_off", {"refs": [refs.ref(r) for r in expenses[:20]], "one_off": "no"})
    )
    calls.append(
        (
            "set_transaction_one_off",
            {"refs": [refs.ref(r) for r in expenses[-20:]], "one_off": "yes"},
        )
    )
    calls.append(("set_transaction_one_off", {"refs": ["txn-nope"], "one_off": "yes"}))
    return calls


def every_delete_call(user):
    """The delete kinds over every planted row they may name (their own turn, so no other
    proposal in it names the same row); previews name no goal, fund, term or account, and a
    transaction's merchant as find_transactions sends it. And calls that error."""
    calls = []
    for ref_type in ("income", "expense", "budget", "goal", "fund", "term", "trip"):
        for row in refs.TYPES[ref_type].rows(user):
            calls.append(("delete_item", {"ref": refs.ref(row)}))
    rows = list(Transaction.objects.for_user(user).order_by("date"))
    calls += [("delete_item", {"ref": refs.ref(row)}) for row in rows if row.is_editable_in_full]
    calls.append(("delete_item", {"ref": refs.ref(rows[0])}))
    calls.append(("delete_item", {"ref": "acct-nope"}))
    calls.append(("delete_item", {"ref": "exp-nope"}))
    for row in rows:
        if row.counterparty_hash:
            calls.append(("delete_merchant_label", {"ref": refs.ref(row)}))
    for room in ContributionRoom.objects.for_user(user):
        calls.append(("delete_room_or_tuition", {"entry": room.kind, "year": room.year}))
    calls.append(("delete_room_or_tuition", {"entry": "tuition", "year": 2001}))
    return calls


def chat_with_every_tool(user, wire):
    """A chat turn in which the model loads every toolset with `use_tools`, then calls every
    read-only tool over the planted data and a propose tool, then answers; the question,
    profile and every tool result are what reach the wire."""
    with_investment_activity(
        with_contributions(
            with_subscriptions(with_funds(with_terms(with_plan(with_holdings(with_budgets(user))))))
        )
    )
    load_all = [("use_tools", {"toolset": key}) for key in toolsets.TOOLSETS]
    wire.script = [load_all, every_tool_call(user), "You spent $80.00 on dining."]
    # Every good propose call becomes a draft (not "at most 10"), so its preview is checked.
    with mock.patch.object(proposals, "MAX_PER_TURN", 1000):
        first = chat.ask(
            user,
            None,
            "How am I doing this month?",
            TimeBudget(200),
            today=transaction_days(user)[-1],
        )
        wire.script = [load_all, every_delete_call(user), "Confirm each delete on its card."]
        chat.ask(
            user,
            first.conversation,
            "Delete what I no longer need.",
            TimeBudget(200),
            today=transaction_days(user)[-1],
        )


# Kinds whose summary may hold text the user typed, since the AI reads it anyway: plan items'
# labels (`plan_items`), category names, and the merchant or e-transfer label of a transaction
# (`transaction`). Any other kind names its thing by reference, amount or date only.
MAY_SAY_WHAT_WAS_TYPED = {
    "add_income_period",
    "add_recurring_expense",
    "add_category",
    "update_category",
    "end_category",
    "add_transaction",
    "set_merchant_label",
    "delete_merchant_label",
}
# Calls for the kinds `every_tool_call` leaves out (their labels are the model's own words).
MORE_PROPOSALS = (
    (
        "add_income_period",
        {
            "label": "Tutoring",
            "kind": "other",
            "amount": "400",
            "basis": "net",
            "frequency": "monthly",
            "start_date": "2099-01-01",
        },
    ),
    (
        "add_recurring_expense",
        {"label": "Rent", "amount": "900", "frequency": "monthly", "start_date": "2099-01-01"},
    ),
)


def with_a_transfer_and_a_label(user):
    """$512.34 that left one account for another whose name carries a canary, and a label on
    each person of the planted e-transfers."""
    day = transaction_days(user)[-1]
    for name, amount in (("Jordan Quinlan's chequing", "-512.34"), ("Priya's savings", "512.34")):
        Transaction.objects.create(
            user=user,
            account=Account.objects.create(user=user, name=name, type="chequing"),
            date=day,
            amount=amount,
            merchant_name="Interac e-Transfer",
            kind="expense" if amount.startswith("-") else "income",
        )
    for row in Transaction.objects.for_user(user).exclude(counterparty_hash=""):
        transactions.set_label(Actor.for_user(user), row, "Roommate")
    return user


def one_draft_a_kind(user):
    """{kind name: a Draft over the planted data}, for every kind there is."""
    today = transaction_days(user)[-1]
    drafts = {}
    for name, arguments in [*every_tool_call(user), *every_delete_call(user), *MORE_PROPOSALS]:
        if name in proposals.KINDS and name not in drafts:
            try:
                drafts[name] = proposals.draft(user, name, arguments, today=today)
            except proposals.ProposalError:
                pass
    return drafts


def adjusted(form, typed):
    """What a proposal's form posts with every box the user can write in holding `typed`."""
    data = {}
    for name, field in form.fields.items():
        value = form[name].value()
        if type(field) is forms.CharField:
            value = typed
        if value is not None and value is not False:
            data[form.add_prefix(name)] = getattr(value, "pk", value)
    return data


# "module:function" of each function that calls ai.gateway.call -> a function that runs it for
# the planted user (with the provider wire mocked) so the harness can check what was sent.
GATEWAY_CALLER_CASES = {
    "apps.ai.suggestions:_suggest": lambda user, wire: ask_about_every_row(
        user, suggestions._suggest
    ),
    "apps.ai.suggestions:_names": lambda user, wire: ask_about_every_row(user, suggestions._names),
    "apps.ai.chat:_converse": chat_with_every_tool,
    "apps.insights.checkins:write_prose": write_every_checkin,
}


# --- The inputs are as dirty as real ones ---


def raw_input_texts():
    texts = [data.decode() for _, data, _ in statements.statement_inputs()[:-1]]
    for line in [*statements.PDF_PREAMBLE, *statements.PDF_ROWS]:
        texts += [text for _, text in line or []]
    return texts + statements.plaid_raw_texts()


def test_the_fake_inputs_carry_every_sensitive_pattern():
    texts = raw_input_texts()
    assert set(scanner.kinds(texts)) == statements.EXPECTED_KINDS
    joined = " ".join(texts).casefold()
    assert [canary for canary in statements.CANARIES if canary not in joined] == []


def test_the_parsers_hand_cleanup_the_sensitive_text():
    """Cleanup, not the parser, is what removes it: parsed descriptions still carry it."""
    descriptions = [
        row.description
        for _, data, kind in statements.statement_inputs()
        for row in parsers.parse(data, debt=kind == "credit_card").rows
    ]
    found = set(scanner.kinds(descriptions))
    assert {"card_number", "email", "phone", "postal_code", "long_digit_string"} <= found


# --- Import, cleanup and Plaid sync leave only prompt-safe fields ---


def test_rows_waiting_for_review_are_prompt_safe(alice):
    import_statements(alice, confirm=False)
    rows = ImportRow.objects.filter(user=alice).select_related("category", "batch__account")
    assert rows.count() == sum(
        len(parsers.parse(data, debt=kind == "credit_card").rows)
        for _, data, kind in statements.statement_inputs()
    )
    assert_prompt_safe([prompt_data.transaction(row) for row in rows])


def test_confirmed_imports_are_prompt_safe(alice):
    import_statements(alice)
    assert ImportRow.objects.filter(user=alice).count() == 0
    assert Transaction.objects.for_user(alice).count() > 40
    assert_prompt_safe(transaction_payloads(alice))
    assert_prompt_safe(account_payloads(alice))


def test_plaid_sync_is_prompt_safe(alice, fake_plaid):
    sync_plaid(alice, fake_plaid)
    payloads = transaction_payloads(alice)
    assert len(payloads) == len(statements.PLAID_TRANSACTIONS)
    assert_prompt_safe(payloads)
    accounts = account_payloads(alice)
    assert {a["balance"] for a in accounts} == {"2410.55", "812.40"}
    assert_prompt_safe(accounts)


def test_the_checkin_cards_name_what_its_prompt_leaves_out(planted):
    """The check-in keeps each card's text for the user (merchants, labels, goals, the bank);
    the planted cards really carry those, and the prompt sends only kinds and figures."""
    numbers = checkin_numbers(planted)
    kinds = {card["kind"] for n in numbers for card in n["cards"]}
    assert {"recurring", "goal_behind", "reconnect"} <= kinds
    texts = json.dumps([card["text"] for n in numbers for card in n["cards"]]).casefold()
    assert "larkspur" in texts and "venmo priya raman" in texts and "1234567" in texts
    assert_prompt_safe([prompt_data.checkin(n) for n in numbers])
    assert "venmo" not in json.dumps([prompt_data.checkin(n) for n in numbers]).casefold()


def test_the_summary_names_what_its_prompt_leaves_out(planted):
    """A summary keeps recurring charges' and goals' names for the user; the planted months
    really carry them, and the prompt sends only their figures."""
    numbers = summary_numbers(planted)
    names = {
        item["name"]
        for n in numbers
        for item in n["recurring"]["new"] + n["recurring"]["price_increases"] + n["goals"]["behind"]
    }
    assert names, "The planted months named no recurring charge or goal."
    payloads = [prompt_data.monthly_summary(n) for n in numbers]
    assert_prompt_safe(payloads)
    sent = json.dumps(payloads).casefold()
    assert [name for name in names if name.casefold() in sent] == []


def test_the_planted_trip_is_left_out_of_averages_by_count_not_name(planted):
    """The trip really leaves rows out of the averages the AI reads; they say "1 trip"."""
    days = transaction_days(planted)
    span = Span.containing(Period.MONTHLY, days[-1])
    sent = [
        prompt_data.income_expenses(planted, span, 12),
        prompt_data.financial_profile(planted, span.next().start),
    ]
    left_out = sent[0]["one_off_spending_left_out_of_averages"]
    assert Decimal(left_out["amount_cad"]) > 0
    assert "1 trip" in left_out["made_up_of"]
    assert "1 trip" in json.dumps(sent[1])
    assert_prompt_safe(sent)
    assert "okafor" not in json.dumps(sent).casefold()


@pytest.mark.parametrize("name", sorted(BUILDER_CASES))
def test_each_prompt_builder_is_prompt_safe(planted, name):
    payloads = BUILDER_CASES[name](planted)
    assert payloads, f"The {name} case built nothing to check."
    assert_prompt_safe(payloads, ALLOWED_TEXT.get(name, ()))


def test_trips_send_names_but_not_flagged_ones(planted):
    day = transaction_days(planted)[-1]
    flagged = planning_services.create_trip(
        Actor.for_user(planted),
        name="Call 416-555-0199",
        start_date=day + timedelta(days=400),
        end_date=day + timedelta(days=401),
    )
    data = prompt_data.trips(planted, day)
    names = {trip["ref"]: trip["name"] for trip in data["trips"]}
    assert TRIP_NAME in names.values() and names[refs.ref(flagged)] is None
    assert "555" not in json.dumps(data)


def test_plan_items_send_labels_but_not_flagged_ones(planted):
    data = prompt_data.plan_items(with_plan(planted), transaction_days(planted)[-1])
    labels = [item["label"] for item in data["income"] + data["recurring_expenses"]]
    assert set(PLAN_LABELS[:2]) <= set(labels) and None in labels
    assert "example.com" not in json.dumps(data)


# --- What the gateway builds and the SDKs send ---

PROVIDER_KEYS = {
    "groq": (GROQ_KEY, ""),
    "cloudflare": (CF_TOKEN, CF_ACCOUNT),
    "anthropic": (ANTHROPIC_KEY, ""),
}
TOOL = {
    "name": "suggest_categories",
    "description": "Suggest a category for each transaction.",
    "parameters": {
        "type": "object",
        "properties": {
            "suggestions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"merchant": {"type": "string"}, "category": {"type": "string"}},
                    "required": ["merchant", "category"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["suggestions"],
        "additionalProperties": False,
    },
}


def use_provider(user, provider):
    api_key, account_id = PROVIDER_KEYS[provider]
    make_key(user, provider, api_key=api_key, account_id=account_id)
    make_settings(user, enabled=True, provider=provider)
    return api_key, account_id


def every_prompt(user):
    """A prompt built from everything the builders make: the most a builder could send."""
    data = {name: case(user) for name, case in BUILDER_CASES.items()}
    return [
        {"role": "system", "content": "You categorize a user's transactions. Answer in JSON."},
        {"role": "user", "content": json.dumps(data)},
    ]


@pytest.mark.parametrize("provider", sorted(PROVIDER_KEYS))
def test_what_reaches_each_provider_is_prompt_safe(planted, wire, provider):
    api_key, account_id = use_provider(planted, provider)
    result = gateway.call(planted, "categorize", every_prompt(planted), tools=[TOOL])
    assert result.text == wire.text
    assert len(wire.requests) == 1
    body = wire.requests[0].content.decode()
    assert_prompt_safe(wire.bodies, TYPED_NAMES)
    # The key travels in a header only; the Cloudflare account ID only in the URL.
    assert api_key not in body and api_key not in str(wire.requests[0].url)
    if account_id:
        assert account_id not in body
    log = LLMCallLog.objects.get(pk=result.log_id)
    assert log.status == CallStatus.OK
    assert_prompt_safe([log.payload, log.response], TYPED_NAMES)


def test_an_echoed_identifier_is_redacted_in_the_call_log(planted, wire):
    use_provider(planted, "groq")
    wire.text = "Card 4111 1111 1111 1111 belongs to jordan.quinlan@example.com"
    result = gateway.call(planted, "chat", every_prompt(planted))
    log = LLMCallLog.objects.get(pk=result.log_id)
    assert scanner.kinds(log.response) == []
    assert "[REDACTED:card_number]" in log.response and "[REDACTED:email]" in log.response


def test_a_builder_that_sent_raw_text_would_be_blocked(planted, wire):
    """The scanner is the second line: raw statement text never leaves, whatever a builder
    does, and the block is logged with pattern types only."""
    use_provider(planted, "groq")
    raw = [{"role": "user", "content": "\n".join(raw_input_texts())}]
    with pytest.raises(gateway.Blocked) as blocked:
        gateway.call(planted, "chat", raw)
    assert set(blocked.value.kinds) == statements.EXPECTED_KINDS
    assert wire.requests == []
    log = LLMCallLog.objects.get(user=planted)
    assert (log.status, log.payload, log.response) == (CallStatus.BLOCKED, "", "")


def test_every_gateway_caller_case_sends_only_prompt_safe_text(planted, wire):
    use_provider(planted, "groq")
    for name, case in GATEWAY_CALLER_CASES.items():
        before = len(wire.requests)
        case(planted, wire)
        assert len(wire.requests) > before, f"{name} sent nothing to check."
        assert_prompt_safe(wire.bodies[before:], TYPED_NAMES)
    assert not LLMCallLog.objects.filter(user=planted, status=CallStatus.BLOCKED).exists()


def test_a_processor_handle_never_reaches_the_wire(planted, wire):
    """ "PAYPAL *JQUINLAN" and the other person-to-person processor rows reach the AI as the
    processor's name only, and aren't offered for a tidier name (your decision, decisions.md:
    "Processor handles never reach the AI")."""
    use_provider(planted, "groq")
    for case in GATEWAY_CALLER_CASES.values():
        case(planted, wire)
    sent = json.dumps(wire.bodies).casefold()
    for label in TYPED_NAMES:  # typed names the AI may see, not handles
        sent = sent.replace(label.casefold(), "")
    for handle in ("jquinlan", "priyaraman", "okafor", "jordan quinlan"):
        assert handle not in sent
    prompts = [
        json.loads(message["content"])
        for body in wire.bodies
        for message in body["messages"]
        if message["role"] in ("user", "tool") and message["content"].startswith("{")
    ]
    merchants = {row["merchant"] for prompt in prompts for row in sent_rows(prompt)}
    assert {"PayPal", "Venmo", "Cash App", "Wise"} <= merchants
    named = {row["merchant"] for prompt in prompts for row in offered_names(prompt)}
    assert not named & {"PayPal", "Venmo", "Cash App", "Wise"}
    assert "Pizza Nova" in merchants and "Pizza Nova" in named


def test_the_richest_planted_profile_fits_the_prompt_budgets_allowance(planted):
    """The prompt budget test plans for a profile of toolsets.PROFILE_ALLOWANCE tokens; every
    planted row (budgets, plan, terms, funds, holdings, room) stays inside it."""
    user = with_contributions(
        with_subscriptions(with_funds(with_terms(with_plan(with_holdings(with_budgets(planted))))))
    )
    sizes = {}
    for day in transaction_days(user):
        profile = json.dumps(prompt_data.financial_profile(user, day), ensure_ascii=False)
        sizes[day] = gateway.estimate_tokens(profile)
    assert max(sizes.values()) <= toolsets.PROFILE_ALLOWANCE


@pytest.mark.parametrize("provider", sorted(PROVIDER_KEYS))
def test_a_chat_turn_with_every_tool_is_prompt_safe_on_each_provider(planted, wire, provider):
    """The question, the profile, the assistant's tool calls and every tool result, as each
    provider's SDK puts them on the wire in the last request of the turn (after a round of
    `use_tools` that loads every toolset), then a second turn of every delete."""
    use_provider(planted, provider)
    chat_with_every_tool(planted, wire)
    assert len(wire.requests) == 6
    assert_prompt_safe(wire.bodies, TYPED_NAMES)
    last = json.dumps(wire.bodies[2])
    assert "get_spending" in last and "net_worth_cad" in last
    deletes = json.dumps(wire.bodies[5], ensure_ascii=False)
    assert "Delete the goal goal-" in deletes and "Projected savings a month" in deletes
    # What became of the first turn's changes goes with the second question.
    assert "still waiting for the user to confirm" in deletes
    assert not LLMCallLog.objects.filter(user=planted, status=CallStatus.BLOCKED).exists()


@pytest.mark.parametrize(
    "typed", ["Zephyrine's surprise", "Zephyrine, zephyrine@example.com"], ids=["name", "email"]
)
def test_what_became_of_every_kind_after_an_adjust_is_prompt_safe(planted, typed, monkeypatch):
    """The card may name a goal, an account or a term; what the AI hears of it later may not,
    also when the user typed the name while adjusting it. An email address in a label (the
    gateway would block every later question in the chat) leaves only what kind it was. The same
    goes for the card a new proposal takes the place of, and one like it the user kept."""
    with_contributions(with_subscriptions(with_funds(with_terms(with_plan(with_budgets(planted))))))
    day, real = transaction_days(planted)[-1], timezone.localdate
    monkeypatch.setattr(timezone, "localdate", lambda *a, **k: real(*a, **k) if a else day)
    drafts = one_draft_a_kind(with_a_transfer_and_a_label(planted))
    assert set(drafts) == set(proposals.KINDS)  # a new kind needs a call above
    leaks = {}
    for name, draft in drafts.items():
        conversation = Conversation.objects.create(user=planted, title="Changes")
        [saved] = proposals.save(planted, conversation, None, [draft])
        said = [proposals.what_became(planted, conversation)]
        if not saved.is_delete:  # a delete has nothing to adjust
            form = proposals.tweak_form(saved, adjusted(proposals.tweak_form(saved), typed))
            assert form.is_valid(), (name, form.errors)
            proposals.tweak(planted, saved, form)
            said.append(proposals.what_became(planted, conversation))
        if draft.kind.about:
            again = {"tool": name, "values": saved.args_data, "summary": "", "preview": {}}
            for kept in ({}, {"kept": True}):
                saved.preview = json.dumps({**saved.preview_data, **kept})
                saved.save()
                same = proposals.load_draft(planted, again)
                heard = proposals.about_earlier(planted, conversation, [same])
                assert ("The user kept" in heard["earlier"]) == bool(kept), name
                said.append(heard["earlier"])
        found = problems(said, PLAN_LABELS)
        if "zephyrine" in str(said).casefold() and name not in MAY_SAY_WHAT_WAS_TYPED:
            found.append("what was typed on the card")
        if found:
            leaks[name] = (found, said)
    assert not leaks


@pytest.mark.parametrize(
    "question",
    [
        "Is card 4111 1111 1111 1111 over budget?",
        "Email me at jordan.quinlan@example.com",
        "My account 1234567 at transit 12345-001",
        "Call 416-555-0199 about rent",
        "Ship it to M5V 2T6",
    ],
)
def test_a_flagged_chat_question_is_blocked_and_never_stored(planted, wire, question):
    from apps.ai.models import ChatMessage, Conversation

    use_provider(planted, "groq")
    with pytest.raises(chat.ChatError) as error:
        chat.ask(planted, None, question, TimeBudget(200))
    assert "Nothing was sent" in error.value.message
    assert wire.requests == []
    assert not Conversation.objects.filter(user=planted).exists()
    assert not ChatMessage.objects.filter(user=planted).exists()
    log = LLMCallLog.objects.get(user=planted)
    assert (log.task, log.status, log.payload) == ("chat", CallStatus.BLOCKED, "")


# --- Coverage: a new prompt builder or gateway caller without a leak case fails here ---


def test_every_prompt_builder_has_a_leak_case():
    defined = {
        name
        for name, value in vars(prompt_data).items()
        if inspect.isfunction(value)
        and value.__module__ == prompt_data.__name__
        and not name.startswith("_")
    }
    assert set(prompt_data.__all__) == defined, "List every public builder in __all__."
    assert set(BUILDER_CASES) == defined, "Add a BUILDER_CASES entry for each builder."


def gateway_callers(source, module):
    """ "module:function" for every call to `ai.gateway.call` in the source, however
    gateway or call was imported ("<module>" for a call outside any function)."""
    tree = ast.parse(source)
    modules, functions = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            names = {alias.name: alias.asname or alias.name for alias in node.names}
            if (node.module or "").endswith("ai.gateway") or (
                node.level and node.module == "gateway"
            ):
                functions |= {asname for name, asname in names.items() if name == "call"}
            if (node.module or "").endswith("ai") or (node.level and node.module is None):
                modules |= {asname for name, asname in names.items() if name == "gateway"}
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.endswith("ai.gateway"):
                    modules.add(alias.asname or alias.name)

    def is_gateway_call(func):
        if isinstance(func, ast.Name):
            return func.id in functions
        if isinstance(func, ast.Attribute) and func.attr == "call":
            return ast.unparse(func.value) in modules
        return False

    found = set()

    def visit(node, scope):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                visit(child, [*scope, child.name])
                continue
            if isinstance(child, ast.Call) and is_gateway_call(child.func):
                found.add(f"{module}:{'.'.join(scope) or '<module>'}")
            visit(child, scope)

    visit(tree, [])
    return found


def app_gateway_callers():
    callers = set()
    for path in sorted((ROOT / "apps").rglob("*.py")):
        relative = path.relative_to(ROOT)
        if "tests" in relative.parts or relative == Path("apps/ai/gateway.py"):
            continue
        module = ".".join(relative.with_suffix("").parts)
        callers |= gateway_callers(path.read_text(), module)
    return callers


def test_every_gateway_caller_has_a_leak_case():
    assert app_gateway_callers() == set(GATEWAY_CALLER_CASES), (
        "Each function that calls ai.gateway.call needs a GATEWAY_CALLER_CASES entry."
    )


@pytest.mark.parametrize(
    "source",
    [
        "from apps.ai import gateway\ndef suggest(u):\n    gateway.call(u, 't', [])",
        "from apps.ai import gateway as gw\ndef suggest(u):\n    gw.call(u, 't', [])",
        "from . import gateway\ndef suggest(u):\n    gateway.call(u, 't', [])",
        "from .gateway import call\ndef suggest(u):\n    call(u, 't', [])",
        "from apps.ai.gateway import call as ask\ndef suggest(u):\n    return ask(u, 't', [])",
        "import apps.ai.gateway\ndef suggest(u):\n    apps.ai.gateway.call(u, 't', [])",
    ],
)
def test_the_caller_finder_sees_each_import_style(source):
    assert gateway_callers(source, "apps.x") == {"apps.x:suggest"}


def test_the_caller_finder_names_methods_and_ignores_other_calls():
    source = (
        "from apps.ai import gateway\n"
        "from apps.core import services\n"
        "class Chat:\n"
        "    def answer(self, u):\n"
        "        return gateway.call(u, 'chat', [])\n"
        "def other(u):\n"
        "    services.call(u)\n"
        "    gateway.tokens_this_month(u)\n"
    )
    assert gateway_callers(source, "apps.x") == {"apps.x:Chat.answer"}
