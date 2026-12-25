"""Sinking funds: what's saved, what each one still needs per month and per week, and whether it's
on track. Computed on the fly in Decimal; nothing here is stored.

Saved so far:
- With a linked account, the account's balance in CAD on the day (its newest balance on or
  before it, a USD one at that day's Bank of Canada rate, as net worth values it). When several
  active funds link the same account, its balance goes to the fund needed soonest first, up to
  each target, and whatever is left to the last one, so no dollar counts twice.
- Without one, the starting amount (dated the fund's start date) plus its adjustments ("Add to
  fund" and "Take out").

A repeating fund starts a new cycle the day after each target date; the date moves on by the
frequency (on the original date's day, the last day of a shorter month). With no linked account
the cost is taken from what's saved as the next cycle begins: anything over the target
carries into the next cycle, a shortfall doesn't (the next cycle starts at $0). A linked
account's balance already shows whatever was spent from it.

Required per month (and per week) is (target − saved) ÷ the months (weeks) left until the target
date, the current one included, rounded up to the cent. "Saved" is what the fund held when the
current month (week) began, or when the fund or its cycle started if that was later, so the
figure stays put all month and what you add this month counts against it: "still needed this
month" is that month's amount less what was added since, never below $0 or above what's left.
When the fund holds less than it did then (money was taken out), what it holds now is what
counts, so the figure is always enough to reach the target.

A fund that starts part-way through a month (after the 1st) asks that month for a share only: its
days left, the start day included, over the days in the month. The later months make up the rest,
so "per month" is what each of them asks for and `first_month` is that share ($2,400 from Dec 24
to Jun 30: $98.97 for December, then $383.51 a month). Only what the fund started with counts as
saved then; anything added since, on the first day too, counts against the share. A fund due in the
month it starts asks for all of it, a repeating fund's later cycles have no such share, and from
its second month on a fund is counted like any other.

Progress is saved ÷ target; a fund is on track when saved is at least the even path from its
(cycle's) start date to the target date. A one-off fund shows Reached once saved meets the target
and Due from its target date; past its date it stops counting in the plan and safe to spend
until its date moves or it's archived.

The monthly plan counts each counting fund's per-month amount this month (or from the month it
starts, at its share), what's left after it spread over the months after this one through its
target month, and for a repeating fund each later month at target ÷ the months between its dates.
Safe to spend today takes off what's still needed this month spread over the days left in it
(`Book.per_day`).

Savings goals ("$10k by August") are funds of kind goal (one-off only), counted the same way:
they share a linked account's split with the funds, have their own line in the plan and come
off safe to spend today with them. `Book(user, today, changes)` works as if unsaved or edited
funds (an AI proposal's goal) were saved."""

import calendar
from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, ROUND_UP, Decimal

from django.utils import timezone

from apps.banking.models import BalanceSnapshot
from apps.core import fx
from apps.core.money import Currency

from .models import FundAdjustment, SinkingFund

ZERO = Decimal("0.00")
CENT = Decimal("0.01")


class State:
    REACHED = "reached"
    DUE = "due"
    NOT_STARTED = "not_started"
    ON_TRACK = "on_track"
    BEHIND = "behind"


STATE_LABELS = {
    State.REACHED: "Reached",
    State.DUE: "Due",
    State.NOT_STARTED: "Not started",
    State.ON_TRACK: "On track",
    State.BEHIND: "Behind",
}


def _up(amount):
    return amount.quantize(CENT, rounding=ROUND_UP)


def _month_index(day):
    return day.year * 12 + day.month - 1


def _monday(day):
    return day - timedelta(days=day.weekday())


def months_left(day, due):
    """Calendar months from the one holding `day` to the one holding `due`, both included."""
    return _month_index(due) - _month_index(day) + 1 if due >= day else 0


def weeks_left(day, due):
    """Monday-to-Sunday weeks from the one holding `day` to the one holding `due`, both
    included."""
    return (_monday(due) - _monday(day)).days // 7 + 1 if due >= day else 0


def _starts_part_way(start, months):
    """Whether the first of a fund's `months` asks for a share only: it starts after the 1st, and
    later months can make up the rest."""
    return start.day > 1 and months > 1


def _from_part_month(need, start, months):
    """(the first month's share, each later month) of `need` over `months`, the first of which
    begins on `start`."""
    in_month = calendar.monthrange(start.year, start.month)[1]
    days = in_month - start.day + 1
    first = _up(need * days / (days + in_month * (months - 1)))
    return first, _up(max(need - first, ZERO) / (months - 1))


def due_date(fund, cycle):
    """The target date of a repeating fund's `cycle` (0 is `target_date`)."""
    if cycle == 0:
        return fund.target_date
    index = _month_index(fund.target_date) + cycle * fund.step_months
    year, month = divmod(index, 12)
    month += 1
    day = min(fund.target_date.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def cycle_on(fund, day):
    """(cycle start, target date) of the cycle holding `day`: a one-off fund has one cycle; a
    repeating fund's next one starts the day after each target date."""
    if not fund.repeats or day <= fund.target_date:
        return fund.start_date, fund.target_date
    step = fund.step_months
    cycle = max((_month_index(day) - _month_index(fund.target_date)) // step - 1, 1)
    while due_date(fund, cycle - 1) >= day:
        cycle -= 1
    while due_date(fund, cycle) < day:
        cycle += 1
    return due_date(fund, cycle - 1) + timedelta(days=1), due_date(fund, cycle)


def manual_saved(fund, adjustments, day, include_day=True):
    """What a fund with no linked account holds on `day`: the starting amount and adjustments
    dated by then (or before it, with `include_day` false), less a repeating fund's target for
    each target date before `day` (taken as the next cycle begins: a surplus carries on, a
    shortfall doesn't)."""
    events = sorted(
        [(fund.start_date, fund.starting_amount)] + [(a.date, a.amount) for a in adjustments],
        key=lambda event: event[0],
    )
    saved, cycle = ZERO, 0
    due = fund.target_date

    def pay_until(when):
        nonlocal saved, cycle, due
        while fund.repeats and due < when:
            saved = max(saved - fund.target_amount, ZERO)
            cycle += 1
            due = due_date(fund, cycle)

    for when, amount in events:
        if when > day or (when == day and not include_day):
            break
        pay_until(when)
        saved += amount
    pay_until(day)
    return max(saved, ZERO)


@dataclass
class FundStatus:
    fund: SinkingFund
    today: date
    cycle_start: date
    due: date
    saved: Decimal
    expected: Decimal  # on the even path today
    per_month: Decimal
    per_week: Decimal
    this_month: Decimal  # still needed this month
    months_left: int
    weeks_left: int
    counts: bool  # in the monthly plan and safe to spend
    unknown: bool = False  # linked account with no balance (or no rate) yet: saved is $0
    shared_with: int = 0  # other active funds linked to the same account
    first_month: Decimal | None = None  # the share a start part-way through a month asks of it

    @property
    def target(self):
        return self.fund.target_amount

    @property
    def remaining(self):
        return max(self.target - self.saved, ZERO)

    @property
    def reached(self):
        return self.saved >= self.target

    @property
    def progress(self):
        """Percent of the target saved, whole numbers, at most 100."""
        share = min(self.saved / self.target * 100, Decimal(100))
        return share.quantize(Decimal(1), rounding=ROUND_HALF_UP)

    @property
    def started(self):
        return self.fund.start_date <= self.today

    @property
    def state(self):
        if self.reached:
            return State.REACHED
        if self.today >= self.due:
            return State.DUE
        if not self.started:
            return State.NOT_STARTED
        return State.ON_TRACK if self.saved >= self.expected else State.BEHIND

    @property
    def state_label(self):
        return STATE_LABELS[self.state]

    @property
    def overdue(self):
        """A one-off fund past its target date: it stops counting until it moves or is
        archived."""
        return self.today > self.due

    @property
    def behind_by(self):
        return max(self.expected - self.saved, ZERO)

    @property
    def later_months(self):
        return max(self.months_left - 1, 0)

    @property
    def later_per_month(self):
        """Each month after this one until the target date: what's left once this month's
        amount is in, spread evenly (the same as per month while on schedule)."""
        if not self.later_months:
            return ZERO
        return _up(self._left_for_later / self.later_months)

    @property
    def _left_for_later(self):
        """What's left to save once the current month's amount is in (the start month's, for a
        fund that starts part-way through a later one)."""
        now = self.first_month if self.first_month and not self.started else self.this_month
        return max(self.remaining - now, ZERO)

    def _month_after_first(self, later):
        """What the plan asks of the `later`th month after a start part-way through one: an even
        amount, the last month taking the rounding."""
        each = self.later_per_month
        return min(each, max(self._left_for_later - each * (later - 1), ZERO))

    def month_amount(self, span):
        """What the plan sets aside for the fund in the month `span`."""
        if not self.counts:
            return ZERO
        index = _month_index(span.start)
        begins = _month_index(max(self.today, self.fund.start_date))
        if index < begins:
            return ZERO
        if index <= _month_index(self.due):
            if self.first_month is not None:
                if index == begins:
                    return self.first_month
                return self._month_after_first(index - begins)
            if not self.started or index == _month_index(self.today):
                return self.per_month
            return self.later_per_month
        if self.fund.repeats:
            return _up(self.target / self.fund.step_months)
        return ZERO


@dataclass
class Book:
    """A user's funds, their adjustments and their linked accounts' balances, loaded once, then
    each fund's status on `today`."""

    user: object
    today: date
    changes: tuple = ()  # unsaved, edited (keeps its pk) or `removed` SinkingFunds
    funds: list = field(default_factory=list)

    def __post_init__(self):
        rows = list(SinkingFund.objects.for_user(self.user).select_related("account"))
        for change in self.changes:
            # A fund marked `removed` (a proposed delete) is left out.
            kept = [] if getattr(change, "removed", False) else [change]
            rows = [row for row in rows if row.pk != change.pk] + kept
        self.funds = sorted(
            rows, key=lambda f: (f.archived, f.target_date, f.name.casefold(), str(f.pk))
        )
        self._adjustments = {}
        for adjustment in FundAdjustment.objects.for_user(self.user).order_by("date"):
            self._adjustments.setdefault(adjustment.fund_id, []).append(adjustment)
        accounts = {f.account_id: f.account for f in self.funds if f.account_id}
        self._history = {}
        rows = (
            BalanceSnapshot.objects.for_user(self.user)
            .filter(account_id__in=accounts, date__lte=self.today)
            .order_by("date")
            .values_list("account_id", "date", "balance")
        )
        for account_id, day, balance in rows:
            dates, balances = self._history.setdefault(account_id, ([], []))
            dates.append(day)
            balances.append(balance)
        self._currency = {pk: account.currency for pk, account in accounts.items()}
        foreign = [pk for pk, cur in self._currency.items() if cur != Currency.CAD]
        self._rates = fx.rates_for([])
        if any(pk in self._history for pk in foreign):
            days = {self.today, self.today - timedelta(days=1)}
            days |= {self.today.replace(day=1) - timedelta(days=1), _monday(self.today)}
            days |= {f.start_date for f in self.funds if f.start_date <= self.today}
            days |= {cycle_on(f, self.today)[0] for f in self.funds}
            first = min(self._history[pk][0][0] for pk in foreign if pk in self._history)
            self._rates = fx.rates_for(d for d in days if first <= d <= self.today)
        self.statuses = [self._status(fund) for fund in self.funds]

    # Saved so far

    def _balance(self, account_id, day):
        """The account's balance in CAD on `day` (never below $0), or None without one."""
        dates, balances = self._history.get(account_id, ([], []))
        index = bisect_right(dates, day)
        if not index:
            return None
        cad = self._rates.to_cad(balances[index - 1], self._currency[account_id], day)
        return None if cad is None else max(cad, ZERO)

    def _sharing(self, fund):
        if fund.archived:
            return [fund]
        return [f for f in self.funds if f.account_id == fund.account_id and not f.archived]

    def _linked(self, fund, balance_day, cycle_day):
        balance = self._balance(fund.account_id, balance_day)
        if balance is None:
            return None
        funds = sorted(
            self._sharing(fund),
            key=lambda f: (cycle_on(f, cycle_day)[1], f.name.casefold(), str(f.pk)),
        )
        left = balance
        for other in funds[:-1]:
            share = min(left, other.target_amount)
            if other.pk == fund.pk:
                return share
            left -= share
        return left

    def saved_at_start(self, fund, day):
        """What the fund held when `day` began (with everything dated that day when it's the
        fund's start date, so the starting amount counts as already saved). None for a linked
        account with no balance yet."""
        if fund.account_id:
            balance_day = day if day == fund.start_date else day - timedelta(days=1)
            return self._linked(fund, balance_day, day)
        adjustments = self._adjustments.get(fund.pk, [])
        return manual_saved(fund, adjustments, day, include_day=day == fund.start_date)

    def saved_now(self, fund):
        if fund.account_id:
            return self._linked(fund, self.today, self.today)
        return manual_saved(fund, self._adjustments.get(fund.pk, []), self.today)

    def adjustments(self, fund):
        return list(self._adjustments.get(fund.pk, []))

    # Status

    def _status(self, fund):
        today = self.today
        cycle_start, due = cycle_on(fund, today)
        target = fund.target_amount
        unknown = False
        first_month = None
        if fund.start_date > today:
            # What it will start with: the starting amount, or the account's balance today.
            if fund.account_id:
                saved = self._linked(fund, today, fund.start_date)
            else:
                saved = self.saved_at_start(fund, fund.start_date)
            unknown = saved is None
            saved = saved or ZERO
            months = months_left(fund.start_date, due)
            weeks = weeks_left(fund.start_date, due)
            need = max(target - saved, ZERO)
            per_month, per_week = _up(need / months), _up(need / weeks)
            if _starts_part_way(fund.start_date, months):
                first_month, per_month = _from_part_month(need, fund.start_date, months)
            this_month = ZERO
        else:
            saved = self.saved_now(fund)
            unknown = saved is None
            saved = saved or ZERO
            remaining = max(target - saved, ZERO)
            months, weeks = months_left(today, due), weeks_left(today, due)
            if due < today:  # a one-off fund past its date
                per_month = per_week = remaining
                this_month = ZERO
            else:
                month_basis = max(today.replace(day=1), cycle_start)
                at_month = self.saved_at_start(fund, month_basis) or ZERO
                part_way = month_basis == fund.start_date and _starts_part_way(month_basis, months)
                if part_way and not fund.account_id:
                    # What's put in on the first day is this month's too, not a head start.
                    at_month = fund.starting_amount
                need = max(target - min(at_month, saved), ZERO)
                per_month = _up(need / months)
                if part_way:
                    first_month, per_month = _from_part_month(need, fund.start_date, months)
                asked = per_month if first_month is None else first_month
                added = max(saved - at_month, ZERO)
                this_month = min(max(asked - added, ZERO), remaining)
                at_week = self.saved_at_start(fund, max(_monday(today), cycle_start)) or ZERO
                per_week = _up(max(target - min(at_week, saved), ZERO) / weeks)
        total_days = (due - cycle_start).days
        if total_days <= 0 or today >= due:
            expected = target
        else:
            elapsed = min(max((today - cycle_start).days, 0), total_days)
            expected = (target * elapsed / total_days).quantize(CENT, rounding=ROUND_HALF_UP)
        shared = len(self._sharing(fund)) - 1 if fund.account_id else 0
        return FundStatus(
            fund=fund,
            today=today,
            cycle_start=cycle_start,
            due=due,
            saved=saved,
            expected=expected,
            per_month=per_month,
            per_week=per_week,
            this_month=this_month,
            months_left=months,
            weeks_left=weeks,
            counts=not fund.archived and due >= today,
            unknown=unknown,
            shared_with=shared,
            first_month=first_month,
        )

    # Totals

    @property
    def active(self):
        return [s for s in self.statuses if not s.fund.archived]

    @property
    def archived(self):
        return [s for s in self.statuses if s.fund.archived]

    def active_of(self, kind):
        return [s for s in self.active if s.fund.kind == kind]

    def archived_of(self, kind):
        return [s for s in self.archived if s.fund.kind == kind]

    def status_of(self, fund):
        return next(s for s in self.statuses if s.fund.pk == fund.pk)

    def month_total(self, span, kind=None):
        """What the plan puts by in the month `span`, for one kind or both."""
        return sum(
            (s.month_amount(span) for s in self.statuses if kind in (None, s.fund.kind)), ZERO
        )

    @property
    def this_month(self):
        """Still needed this month across the funds and goals that count."""
        return sum((s.this_month for s in self.statuses if s.counts), ZERO)

    def this_month_of(self, kind):
        return sum((s.this_month for s in self.statuses if s.counts and s.fund.kind == kind), ZERO)

    @property
    def days_left(self):
        last = calendar.monthrange(self.today.year, self.today.month)[1]
        return last - self.today.day + 1

    @property
    def per_day(self):
        """What's still needed this month spread over its days left, today included, rounded
        up to the cent."""
        return _up(self.this_month / self.days_left)


def book_for(user, today=None):
    return Book(user, today or timezone.localdate())
