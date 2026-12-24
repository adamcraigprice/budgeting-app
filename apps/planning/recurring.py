"""Recurring charges found in a user's transactions, and the subscription audit, computed on the
fly per page view (decisions.md, "Recurring expense detection and the subscription audit").
Only dismissals are stored (RecurringDismissal); confirming a candidate makes a
RecurringExpense with source detected (planning.services.confirm_detected).

Detection reads LOOKBACK_MONTHS of expense transactions (never transfers, refunds or income),
grouped by `Transaction.merchant_key` across all the user's accounts. A merchant is a candidate
when its latest run of charges is evenly spaced at one cadence (CADENCES: days between each
charge and the one before), has at least MIN_CHARGES charges (MIN_YEARLY_CHARGES for yearly),
and every charge in the run is within AMOUNT_SHARE or AMOUNT_DOLLARS (whichever is wider) of
the run's median in CAD. One whose last charge is more than STALE_INTERVALS intervals ago, or
whose merchant a recurring expense that hasn't ended already covers, or that the user
dismissed, isn't offered.

Money is Decimal: USD charges count in CAD at the Bank of Canada rate on their date (a charge
with no rate is left out and counted). Monthly equivalents (amount x payments a year / 12) are
for display only; the plan keeps each real payment date."""

import calendar
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from apps.budgets.periods import CENT
from apps.core import fx
from apps.core.money import Currency
from apps.transactions.models import Transaction, TransactionKind, merchant_key

from .models import RecurringDismissal, RecurringExpense
from .schedule import PAYMENTS_PER_YEAR, Frequency, interval_days, next_date

LOOKBACK_MONTHS = 13
# (frequency, fewest days, most days) between a charge and the one before it.
CADENCES = (
    (Frequency.WEEKLY, 5, 9),
    (Frequency.BIWEEKLY, 11, 17),
    (Frequency.MONTHLY, 28, 33),
    (Frequency.QUARTERLY, 85, 97),
    (Frequency.YEARLY, 355, 375),
)
MIN_CHARGES = 3
MIN_YEARLY_CHARGES = 2
AMOUNT_SHARE = Decimal("0.10")
AMOUNT_DOLLARS = Decimal("2.00")
# A candidate whose last charge is older than this many intervals isn't offered, and a
# confirmed subscription with no charge in as long is flagged "no charge lately".
STALE_INTERVALS = Decimal("1.5")
# Charges in this category (by name, any case) or one of its subcategories pre-flag a
# candidate as a subscription.
SUBSCRIPTIONS = "subscriptions"
ZERO = Decimal("0.00")


def _cents(amount):
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def months_before(day, months):
    """The same day `months` months earlier (the month's last day when it's shorter)."""
    year, month = divmod(day.year * 12 + day.month - 1 - months, 12)
    month += 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def monthly_equivalent(amount, frequency):
    """`amount` paid at `frequency` as a monthly figure, rounded to the cent (weekly x 52/12,
    every 2 weeks x 26/12, twice a month x 2, every 3 months / 3, yearly / 12); $0 for a
    one-off."""
    per_year = PAYMENTS_PER_YEAR.get(frequency)
    return _cents(amount * per_year / 12) if per_year else ZERO


def yearly_equivalent(amount, frequency):
    per_year = PAYMENTS_PER_YEAR.get(frequency)
    return _cents(amount * per_year) if per_year else ZERO


def is_stale(last, frequency, today):
    """More than STALE_INTERVALS intervals since `last`."""
    return Decimal((today - last).days) > STALE_INTERVALS * interval_days(frequency)


@dataclass(frozen=True)
class Charge:
    transaction: Transaction
    amount: Decimal  # money out, positive, in the transaction's currency
    cad: Decimal  # the same in CAD

    @property
    def date(self):
        return self.transaction.date

    @property
    def currency(self):
        return self.transaction.currency


@dataclass(frozen=True)
class PriceChange:
    """The latest charge differs from the one before it (compared in their own currency, so a
    USD price doesn't "change" with the exchange rate)."""

    was: Decimal
    now: Decimal
    currency: str

    @property
    def is_increase(self):
        return self.now > self.was


def price_change(charges):
    if len(charges) < 2:
        return None
    previous, latest = charges[-2], charges[-1]
    if previous.currency != latest.currency or previous.amount == latest.amount:
        return None
    return PriceChange(previous.amount, latest.amount, latest.currency)


def _is_subscriptions(category):
    if category is None:
        return False
    if category.name.casefold() == SUBSCRIPTIONS:
        return True
    parent = category.parent
    return parent is not None and parent.name.casefold() == SUBSCRIPTIONS


def _common_category(charges):
    """The category most of the charges have (uncategorized ones aside); a tie goes to the
    one charged most recently. None when none has a category."""
    counts = Counter(c.transaction.category_id for c in charges if c.transaction.category_id)
    if not counts:
        return None
    best = max(counts.values())
    for charge in reversed(charges):
        if counts.get(charge.transaction.category_id) == best:
            return charge.transaction.category
    return None  # pragma: no cover


def is_about(amount, usual):
    """True when `amount` is close enough to `usual` to be the same bill (both in CAD)."""
    return abs(amount - usual) <= max(usual * AMOUNT_SHARE, AMOUNT_DOLLARS)


def _amounts_agree(charges):
    median = statistics.median(c.cad for c in charges)
    return all(is_about(c.cad, median) for c in charges)


def regular_run(charges):
    """(frequency, the run of charges, oldest first) for the latest run of evenly spaced
    charges with agreeing amounts, or None. `charges` are one merchant's, oldest first."""
    for frequency, fewest, most in CADENCES:
        run = [charges[-1]]
        for charge in reversed(charges[:-1]):
            if fewest <= (run[-1].date - charge.date).days <= most:
                run.append(charge)
            else:
                break
        need = MIN_YEARLY_CHARGES if frequency == Frequency.YEARLY else MIN_CHARGES
        if len(run) >= need:
            run.reverse()
            return (frequency, run) if _amounts_agree(run) else None
    return None


@dataclass
class Candidate:
    """A recurring charge detected in the transactions, waiting for Confirm or Dismiss."""

    merchant_key: str
    frequency: str
    charges: list  # the regular run, oldest first
    category: object  # the most common Category, or None
    is_subscription: bool  # pre-flagged from the category

    @property
    def latest(self):
        return self.charges[-1]

    @property
    def merchant_name(self):
        return self.latest.transaction.merchant_name

    @property
    def amount(self):
        """The latest charge in CAD: what confirming plans for each payment."""
        return self.latest.cad

    @property
    def last_date(self):
        return self.latest.date

    @property
    def first_date(self):
        return self.charges[0].date

    @property
    def next_date(self):
        return next_date(self.frequency, self.last_date, self.last_date)

    @property
    def monthly(self):
        return monthly_equivalent(self.amount, self.frequency)

    @property
    def price_change(self):
        return price_change(self.charges)

    def get_frequency_display(self):
        return Frequency(self.frequency).label


@dataclass
class Item:
    """A recurring expense that hasn't ended, with the charges that match its merchant."""

    expense: RecurringExpense
    charges: list  # matching charges in the lookback, oldest first
    today: date

    @property
    def monthly(self):
        return monthly_equivalent(self.expense.amount, self.expense.frequency)

    @property
    def yearly(self):
        return yearly_equivalent(self.expense.amount, self.expense.frequency)

    @property
    def last_charge(self):
        return self.charges[-1] if self.charges else None

    @property
    def next_date(self):
        """The plan's next payment date, today or later (None once it has ended)."""
        start = max(self.today, self.expense.start_date)
        found = self.expense.payment_dates(start, start + timedelta(days=400))
        return found[0] if found else None

    @property
    def starts_later(self):
        return self.expense.start_date > self.today

    @property
    def price_change(self):
        return price_change(self.charges)

    @property
    def quiet(self):
        """A subscription with no matching charge in STALE_INTERVALS intervals (counted from
        its start date when that's later, so a new one isn't flagged)."""
        if not self.expense.is_subscription:
            return False
        since = self.expense.start_date
        if self.charges:
            since = max(since, self.last_charge.date)
        return is_stale(since, self.expense.frequency, self.today)


@dataclass
class Audit:
    today: date
    items: list = field(default_factory=list)  # recurring expenses active today
    upcoming: list = field(default_factory=list)  # the ones that start after today
    candidates: list = field(default_factory=list)  # most per month first
    dismissed: list = field(default_factory=list)
    unconverted: int = 0  # USD charges with no exchange rate, left out

    @property
    def subscriptions(self):
        return [i for i in self.items if i.expense.is_subscription]

    @property
    def upcoming_subscriptions(self):
        return [i for i in self.upcoming if i.expense.is_subscription]

    @property
    def bills(self):
        """Every recurring expense that isn't a subscription, the ones that start later too: a
        bill typed in with its next due date is on the list at once."""
        found = [i for i in (*self.items, *self.upcoming) if not i.expense.is_subscription]
        return sorted(found, key=_most_per_month_first)

    @property
    def bills_total(self):
        return sum((i.monthly for i in self.bills), ZERO)

    @property
    def bills_starting_later(self):
        return sum(i.starts_later for i in self.bills)

    @property
    def next_bill(self):
        """The bill or subscription paid next."""
        dated = [i for i in (*self.items, *self.upcoming) if i.next_date]
        return min(dated, key=lambda i: (i.next_date, -i.expense.amount), default=None)

    @property
    def monthly_total(self):
        return sum((i.monthly for i in self.subscriptions), ZERO)

    @property
    def yearly_total(self):
        return sum((i.yearly for i in self.subscriptions), ZERO)

    @property
    def detected_subscriptions(self):
        """Candidates pre-flagged as subscriptions: the headline's "N more detected"."""
        return [c for c in self.candidates if c.is_subscription]

    def candidate(self, key):
        return next((c for c in self.candidates if c.merchant_key == key), None)


def _most_per_month_first(item):
    return -item.monthly, item.expense.label.casefold()


def expense_keys(expense):
    """The merchant keys a recurring expense covers, the surest first: its merchant's, then its
    label's."""
    keys = merchant_key(expense.merchant or ""), merchant_key(expense.label)
    return tuple(dict.fromkeys(k for k in keys if k))


def charges_by_merchant(user, today):
    """({merchant_key: [Charge, oldest first]}, unconverted count) for request.user's expense
    charges in the LOOKBACK_MONTHS to today."""
    rows = list(
        Transaction.objects.for_user(user)
        .filter(
            kind=TransactionKind.EXPENSE,
            amount__lt=0,
            date__gte=months_before(today, LOOKBACK_MONTHS),
            date__lte=today,
        )
        .select_related("category__parent")
        .order_by("date", "created_at")
    )
    rates = fx.rates_for(r.date for r in rows if r.currency != Currency.CAD)
    groups, unconverted = defaultdict(list), 0
    for row in rows:
        amount = -row.amount
        cad = rates.to_cad(amount, row.currency, row.date)
        if cad is None:
            unconverted += 1
            continue
        groups[row.merchant_key].append(Charge(row, amount, cad))
    return groups, unconverted


def audit(user, today):
    """Every recurring expense that hasn't ended with its charges (the ones that start after
    today apart, in `upcoming`), and the candidates on offer."""
    groups, unconverted = charges_by_merchant(user, today)
    expenses = list(
        RecurringExpense.objects.for_user(user).select_related("category").order_by("start_date")
    )
    result = Audit(today=today, unconverted=unconverted)
    covered = set()
    for expense in expenses:
        keys = expense_keys(expense)
        if expense.has_ended(today):
            continue
        covered.update(keys)
        if expense.frequency == Frequency.ONCE:
            continue
        # The label's charges only when the merchant has none: "Rent" may name an older place.
        key = next((k for k in keys if groups.get(k)), None)
        item = Item(expense, groups.get(key, []) if key else [], today)
        (result.upcoming if item.starts_later else result.items).append(item)
    result.items.sort(key=_most_per_month_first)
    result.upcoming.sort(key=_most_per_month_first)
    result.dismissed = list(RecurringDismissal.objects.for_user(user))
    dismissed = {d.merchant_key for d in result.dismissed}
    for key, charges in groups.items():
        if not key or key in covered or key in dismissed:
            continue
        found = regular_run(charges)
        if found is None:
            continue
        frequency, run = found
        if is_stale(run[-1].date, frequency, today):
            continue
        category = _common_category(run)
        result.candidates.append(
            Candidate(key, frequency, run, category, _is_subscriptions(category))
        )
    result.candidates.sort(key=lambda c: (-c.monthly, c.merchant_key))
    return result
