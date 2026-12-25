"""What Home says about today, in plain sentences and a short list: how the month is going, what
comes in and goes out in the next two weeks, and the questions worth asking the assistant.
Python writes all of it from figures the page already has; the AI only answers when asked."""

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from django.urls import reverse

from apps.core import dates
from apps.planning.models import Basis, IncomePeriod, RecurringExpense
from apps.planning.netpay import NetPay
from apps.planning.recurring import is_about
from apps.transactions.models import Transaction

DAYS_AHEAD = 14
# A bill charged this many days before its date was that bill, paid early.
EARLY_DAYS = 4
RECENT = 8

IN, OUT = "in", "out"


@dataclass
class Event:
    """One payment due, in or out, in CAD."""

    date: date
    label: str
    amount: Decimal
    direction: str
    url: str
    likely: bool = False  # seen in the transactions, not confirmed by the user


@dataclass
class ComingUp:
    today: date
    events: list = field(default_factory=list)  # soonest first

    @property
    def until(self):
        return self.today + timedelta(days=DAYS_AHEAD)

    @property
    def next_pay(self):
        return next((event for event in self.events if event.direction == IN), None)

    @property
    def due(self):
        """What's due before the next pay (or in the whole window, when none is planned)."""
        pay = self.next_pay
        return sum(
            (
                event.amount
                for event in self.events
                if event.direction == OUT and (pay is None or event.date <= pay.date)
            ),
            Decimal(0),
        )


def coming_up(user, today, audit):
    """Planned income and expenses, and charges that look regular, from today for DAYS_AHEAD
    days. `audit` is `recurring.audit`, which the page already holds."""
    result = ComingUp(today)
    incomes = list(IncomePeriod.objects.for_user(user).select_related("term"))
    net_pay = None
    for income in incomes:
        for day in income.payment_dates(today, result.until):
            amount = income.amount
            if income.basis == Basis.GROSS:
                net_pay = net_pay or NetPay(user, incomes)
                amount = net_pay.net_of(amount, day.year)
            result.events.append(Event(day, income.label, amount, IN, income.get_absolute_url()))
    charges = {item.expense.pk: item.charges for item in audit.items}
    for expense in RecurringExpense.objects.for_user(user).select_related("term"):
        # The bill itself, a little early: not something small from the same company.
        paid = [
            charge.date
            for charge in charges.get(expense.pk, [])
            if charge.date <= today and is_about(charge.cad, expense.amount)
        ]
        for day in expense.payment_dates(today, result.until):
            if any((day - each).days <= EARLY_DAYS for each in paid):
                continue
            result.events.append(
                Event(day, expense.label, expense.amount, OUT, expense.get_absolute_url())
            )
    for candidate in audit.candidates:
        day = candidate.next_date
        if day and today <= day <= result.until:
            url = reverse("recurring") + "#detected"
            name = candidate.merchant_name
            result.events.append(Event(day, name, candidate.amount, OUT, url, likely=True))
    result.events.sort(key=lambda event: (event.date, event.direction, event.label.casefold()))
    return result


def recent(user):
    return (
        Transaction.objects.for_user(user)
        .select_related("account", "category", "category__parent")
        .order_by("-date", "-created_at")[:RECENT]
    )


def _money(amount):
    return f"${amount:,.2f}"


def _day(day, today):
    if day == today:
        return "today"
    if day == today + timedelta(days=1):
        return "tomorrow"
    return dates.month_day(day)


def _days(count):
    return f"{count} day{'' if count == 1 else 's'}"


# The headline before there's anything to say about spending.
WELCOME = "Welcome. Let's bring in your money."


def brief(today, safe, budgets, coming):
    """(headline, the sentences under it): the month so far against the budgets, the budget
    furthest over, then the next pay and the bills before it. `safe` is `rollover.today_for`,
    `budgets` this month's `summary.overview` and `coming` a ComingUp."""
    left = (budgets.span.end - today).days
    to_go = f"with {_days(left)} to go" if left else "on the last day of the month"
    lines = []
    if not budgets.rows:
        spent = budgets.unbudgeted_spent
        headline = f"You've spent {_money(spent)} so far this month."
        if spent < 0:
            headline = f"You've had {_money(-spent)} more back than you've spent this month."
    elif budgets.total_over > 0:
        headline = f"You're {_money(budgets.total_over)} over this month's budgets {to_go}."
    elif safe.total_per_day > 0:
        headline = f"You can spend about {_money(safe.total_per_day)} today."
        lines.append(f"{_money(budgets.total_remaining)} is left in your budgets, {to_go}.")
    else:
        headline = f"{_money(budgets.total_remaining)} is left in this month's budgets, {to_go}."
    over = sorted((row for row in budgets.rows if row.over), key=lambda row: -row.over_by)
    if over:
        worst = over[0]
        others = f", and {len(over) - 1} more {'is' if len(over) == 2 else 'are'} over"
        lines.append(
            f"{worst.budget.category} is {_money(worst.over_by)} over"
            f"{others if len(over) > 1 else ''}."
        )
    pay = coming.next_pay
    if pay and coming.due:
        lines.append(
            f"{_money(pay.amount)} comes in {_on(pay.date, today)}, after "
            f"{_money(coming.due)} of bills."
        )
    elif pay:
        lines.append(
            f"{_money(pay.amount)} comes in {_on(pay.date, today)}, and no bills are due before."
        )
    elif coming.due:
        lines.append(f"{_money(coming.due)} of bills is due in the next two weeks.")
    return headline, lines


def _on(day, today):
    words = _day(day, today)
    return words if words in ("today", "tomorrow") else f"on {words}"


def questions(budgets, coming):
    """Up to three questions for the ask box, the most pressing first."""
    found = []
    over = sorted((row for row in budgets.rows if row.over), key=lambda row: -row.over_by)
    if over:
        found.append(f"Why is {over[0].budget.category} over budget this month?")
        found.append("Where could I cut back for the rest of the month?")
    if coming.due and coming.next_pay:
        found.append("Can I cover my bills until my next pay?")
    found += ["How am I doing this month?", "What changed in my spending this month?"]
    if not budgets.rows:
        found.insert(0, "Suggest budgets from what I usually spend.")
    return found[:3]
