"""Rollover and safe to spend, in Decimal and Python.

A budget with rollover on settles each of its periods once the period has closed (the daily cron,
`settle`). Rollover counts from `Budget.rollover_since`, the start of the period in which the mode
(or the period length) last changed; one such stretch is a run, and carry only flows within a run.

- carry_forward: a period's leftover adds to the next and an overspend comes off it ($40 over a
  $300 month leaves $260 next month). What a period can spend never goes below $0, and the rest of
  a deficit keeps carrying. No cap on the balance.
- to_savings: nothing carries. The leftover (never below $0) is tallied as set aside, a reminder to
  move it to savings yourself; nothing moves money. Overspending is absorbed.

Spending is counted as on the budgets page (`summary`): net expense rows in the budget's category
and its subcategories, USD at the rate on its date; a net refund counts as $0 spent. A period
holding USD rows with no rate yet is re-settled until they have one.

Settled entries are a record, but the data wins: a transaction added, edited or deleted in a
settled period marks the budget (`mark_changed`, from signals.py), and that entry and every later
one are worked out again from the transactions, in memory for the pages and saved by the next cron
run. `budgeted` keeps the amount the period was first settled with."""

from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_DOWN, Decimal

from django.db.models import Q
from django.utils import timezone

from apps.core import fx
from apps.core.money import Currency
from apps.transactions.models import Transaction, TransactionKind

from .models import Budget, RolloverMode
from .periods import CENT, Span

ZERO = Decimal("0.00")


@dataclass(frozen=True)
class Settlement:
    """One closed period, saved or worked out in memory."""

    span: Span
    run_start: date
    mode: str
    budgeted: Decimal
    carried_in: Decimal
    spent: Decimal
    unconverted: int = 0

    @property
    def available(self):
        return max(self.budgeted + self.carried_in, ZERO)

    @property
    def leftover(self):
        return self.budgeted + self.carried_in - self.spent

    @property
    def carried_out(self):
        return self.leftover if self.mode == RolloverMode.CARRY_FORWARD else ZERO

    @property
    def set_aside(self):
        return max(self.leftover, ZERO) if self.mode == RolloverMode.TO_SAVINGS else ZERO

    def fields(self):
        return {
            "run_start": self.run_start,
            "period": self.span.period,
            "period_start": self.span.start,
            "period_end": self.span.end,
            "mode": self.mode,
            "budgeted": self.budgeted,
            "carried_in": self.carried_in,
            "spent": self.spent,
            "carried_out": self.carried_out,
            "set_aside": self.set_aside,
            "unconverted": self.unconverted,
        }

    def matches(self, entry):
        return all(getattr(entry, name) == value for name, value in self.fields().items())


def mark_changed(user_id, day):
    """A transaction dated `day` changed: every budget of the user with an entry settled on or
    after it is re-settled from that day."""
    (
        Budget.objects.filter(user_id=user_id, rollover_entries__period_end__gte=day)
        .exclude(resettle_from__lte=day)
        .update(resettle_from=day)
    )


def spending(budget, start, end, period=None):
    """{period start: (spent, unconverted)} for the budget's periods (or periods of another
    length, for an earlier run) between `start` and `end`."""
    period = period or budget.period
    rows = list(
        Transaction.objects.filter(
            Q(category_id=budget.category_id) | Q(category__parent_id=budget.category_id),
            user_id=budget.user_id,
            kind=TransactionKind.EXPENSE,
            date__gte=start,
            date__lte=end,
        ).values_list("amount", "currency", "date")
    )
    rates = fx.rates_for(day for _amount, currency, day in rows if currency != Currency.CAD)
    totals = {}
    for amount, currency, day in rows:
        key = Span.containing(period, day).start
        spent, unconverted = totals.get(key, (ZERO, 0))
        cad = rates.to_cad(amount, currency, day)
        if cad is None:
            totals[key] = (spent, unconverted + 1)
        else:
            totals[key] = (spent - cad, unconverted)
    return totals


def _closed_spans(budget, today):
    """The current run's periods that have closed by `today`, oldest first."""
    if not budget.rolls_over or budget.rollover_since is None:
        return []
    first = Span.containing(budget.period, max(budget.rollover_since, budget.start_date))
    spans, span = [], first
    while span.end < today and (budget.end_date is None or span.start <= budget.end_date):
        spans.append(span)
        span = span.next()
    return spans


def _is_current(entry, budget):
    return entry.unconverted == 0 and (
        budget.resettle_from is None or entry.period_end < budget.resettle_from
    )


def _walk(budget, items):
    """Settles one run in order. `items` is [(span, run_start, mode, stored entry or None)];
    stored entries before the first one that is stale or missing are kept as they are."""
    stale = (i for i, (*_, e) in enumerate(items) if e is None or not _is_current(e, budget))
    redo = next(stale, len(items))
    totals = {}
    if redo < len(items):
        totals = spending(budget, items[redo][0].start, items[-1][0].end, items[0][0].period)
    result, carry = [], ZERO
    for i, (span, run_start, mode, entry) in enumerate(items):
        if i < redo:
            settled = Settlement(
                span, run_start, mode, entry.budgeted, entry.carried_in, entry.spent
            )
        else:
            spent, unconverted = totals.get(span.start, (ZERO, 0))
            budgeted = entry.budgeted if entry is not None else budget.amount
            carried_in = carry if mode == RolloverMode.CARRY_FORWARD else ZERO
            settled = Settlement(
                span, run_start, mode, budgeted, carried_in, max(spent, ZERO), unconverted
            )
        result.append((settled, entry))
        carry = settled.carried_out
    return result


def _runs(budget, today, entries):
    """([(settlement, stored entry or None)] for every settled period: the earlier runs' entries
    and the current run's closed periods, each run in order; stored entries of the current run
    that no longer hold a closed period, such as after moving the start date)."""
    by_run = {}
    for entry in entries:
        by_run.setdefault(entry.run_start, []).append(entry)
    current = by_run.pop(budget.rollover_since, []) if budget.rolls_over else []
    out = []
    for run_start in sorted(by_run):
        items = [
            (Span(e.period, e.period_start, e.period_end), run_start, e.mode, e)
            for e in by_run[run_start]
        ]
        out.extend(_walk(budget, items))  # reads transactions only from a stale entry on
    stored = {entry.period_start: entry for entry in current}
    items = [
        (span, budget.rollover_since, budget.rollover_mode, stored.get(span.start))
        for span in _closed_spans(budget, today)
    ]
    if items:
        out.extend(_walk(budget, items))
    kept = {span.start for span, *_ in items}
    return out, [entry for entry in current if entry.period_start not in kept]


def settlements(budget, today=None):
    """Every settled period of the budget, as the data says now (saved or not)."""
    today = today or timezone.localdate()
    entries = list(budget.rollover_entries.order_by("period_start"))
    return [settled for settled, _entry in _runs(budget, today, entries)[0]]


def carried_into(budget, settled, span):
    """What earlier periods bring into `span`, one of the budget's own periods: their leftover, or
    their overspend as a negative amount. `settled` is `settlements(budget)`."""
    closed = next((s for s in settled if s.span == span), None)
    if closed is not None:
        return closed.carried_in
    if (
        budget.rollover_mode == RolloverMode.CARRY_FORWARD
        and settled
        and settled[-1].run_start == budget.rollover_since
        and settled[-1].span == span.previous()
    ):
        return settled[-1].carried_out
    return ZERO


def settle(actor, user, today=None):
    """Saves the settlements of the user's budgets that differ from what's stored (new closed
    periods, and periods whose transactions changed). Idempotent. Returns how many entries were
    written."""
    from . import services

    today = today or timezone.localdate()
    written = 0
    budgets = Budget.objects.for_user(user).filter(
        ~Q(rollover_mode=RolloverMode.NONE) | Q(resettle_from__isnull=False)
    )
    for budget in budgets:
        marked = budget.resettle_from
        entries = list(budget.rollover_entries.order_by("period_start"))
        out, orphans = _runs(budget, today, entries)
        for settled, entry in out:
            if entry is not None and settled.matches(entry):
                continue
            services.save_rollover_entry(actor, budget, entry, settled.fields())
            written += 1
        for entry in orphans:
            services.delete_rollover_entry(actor, entry)
            written += 1
        if marked is not None:
            # Only clears the mark it read: a newer, earlier mark stays for the next run.
            Budget.objects.filter(pk=budget.pk, resettle_from=marked).update(resettle_from=None)
    return written


@dataclass
class SafeRow:
    """A budget's current period (in its own length) and what's safe to spend today."""

    budget: Budget
    span: Span
    amount: Decimal
    carried_in: Decimal
    spent: Decimal
    days_left: int
    counts_in_total: bool
    unconverted: int = 0

    @property
    def available(self):
        return max(self.amount + self.carried_in, ZERO)

    @property
    def left(self):
        return self.available - self.spent

    @property
    def overspend_carried(self):
        return max(-self.carried_in, ZERO)

    @property
    def per_day(self):
        return (max(self.left, ZERO) / self.days_left).quantize(CENT, rounding=ROUND_DOWN)


@dataclass
class SetAsideRow:
    budget: Budget
    last: Settlement | None  # the latest settled period
    total: Decimal  # every set-aside period so far


@dataclass
class Today:
    day: date
    rows: list = field(default_factory=list)
    set_aside: list = field(default_factory=list)
    funds_this_month: Decimal = ZERO  # fund and goal contributions still needed this month
    funds_per_day: Decimal = ZERO  # that, over the days left in the month

    @property
    def budgets_per_day(self):
        return sum((row.per_day for row in self.rows if row.counts_in_total), ZERO)

    @property
    def total_per_day(self):
        """The headline: the budgets' per-day amounts less the funds' and goals' (never below
        $0)."""
        return max(self.budgets_per_day - self.funds_per_day, ZERO)

    @property
    def last_set_aside(self):
        return sum((row.last.set_aside for row in self.set_aside if row.last), ZERO)

    @property
    def total_set_aside(self):
        return sum((row.total for row in self.set_aside), ZERO)

    @property
    def unconverted(self):
        return sum(row.unconverted for row in self.rows)


def today_for(user, today=None):
    """Safe to spend today for every budget active today, and the set-aside tally. The headline
    takes off the sinking fund and goal contributions still needed this month, spread over its
    days left (`funds.Book.per_day`)."""
    from .funds import Book
    from .summary import _tree_key

    today = today or timezone.localdate()
    book = Book(user, today)
    result = Today(today, funds_this_month=book.this_month, funds_per_day=book.per_day)
    budgets = sorted(
        Budget.objects.for_user(user).select_related("category", "category__parent"),
        key=lambda b: _tree_key(b.category),
    )
    active = [b for b in budgets if b.is_active_during(Span(b.period, today, today))]
    active_ids = {b.category_id for b in active}
    for budget in budgets:
        settled = settlements(budget, today)
        if settled and any(s.mode == RolloverMode.TO_SAVINGS for s in settled):
            saving = [s for s in settled if s.mode == RolloverMode.TO_SAVINGS]
            last = settled[-1] if settled[-1].mode == RolloverMode.TO_SAVINGS else None
            result.set_aside.append(
                SetAsideRow(budget, last, sum((s.set_aside for s in saving), ZERO))
            )
        if budget not in active:
            continue
        span = Span.containing(budget.period, today)
        spent, unconverted = spending(budget, span.start, span.end).get(span.start, (ZERO, 0))
        result.rows.append(
            SafeRow(
                budget=budget,
                span=span,
                amount=budget.amount,
                carried_in=carried_into(budget, settled, span),
                spent=max(spent, ZERO),
                days_left=(span.end - today).days + 1,
                # A subcategory's budget sits inside its parent's, so only the parent's counts.
                counts_in_total=budget.category.parent_id not in active_ids,
                unconverted=unconverted,
            )
        )
    return result
