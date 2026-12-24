"""One-off spending: big single expenses that forecasts leave out (decisions.md, "One-off
expenses left out of forecasts"). Actual totals, charts and budgets never use this.

An expense row is a one-off when the user said so (`Transaction.one_off` yes). Left on
automatic, it is one when its merchant isn't a recurring charge (a recurring expense covers it,
or detection finds a regular run) and either it falls in one of the user's trips
(`planning.Trip`, any amount: rent paid while away stays in) or it is at least MIN_AMOUNT in
CAD and at least MULTIPLE times the median purchase in its top-level category over the
WINDOW_MONTHS before its date (every expense when the category has fewer than MIN_PURCHASES
there, or the row is uncategorized). The user's "no" always wins. Nothing automatic is stored:
the status is worked out when read, so a row's status follows its category's history and trips
rather than which page asks.

Money is Decimal: USD rows count in CAD at the Bank of Canada rate on their date; a row with no
rate can't be compared, so it is only a one-off when the user marked it or it is in a trip (and
then isn't in the totals' amount)."""

import statistics
from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from django.utils import timezone

from apps.core import fx
from apps.core.money import Currency

from .models import OneOff, Transaction, TransactionKind

MIN_AMOUNT = Decimal("250.00")
MULTIPLE = Decimal("3")
WINDOW_MONTHS = 12
MIN_PURCHASES = 5
ZERO = Decimal("0.00")
TENTH = Decimal("0.1")

LARGE = "large"
TRIP = "trip"
USER = "user"
# The badge's short words for each reason.
SHORT = {LARGE: "large purchase", TRIP: "trip", USER: "marked by you"}


@dataclass(frozen=True)
class Reason:
    kind: str  # LARGE, TRIP or USER
    multiple: Decimal | None = None  # the row over its median, to one decimal (LARGE only)
    category: str = ""  # the top-level category compared against; "" for every expense
    trip: str = ""  # the trip's name (TRIP only): for the page, never for the AI

    @property
    def short(self):
        return SHORT[self.kind]

    def __str__(self):
        if self.kind == USER:
            return "Marked by you"
        if self.kind == TRIP:
            return f"In trip: {self.trip}"
        usual = f"your usual {self.category} purchase" if self.category else "your usual purchase"
        return f"{self.multiple}x {usual}"


@dataclass(frozen=True)
class Item:
    transaction: Transaction
    cad: Decimal | None  # money out, positive, in CAD (None: a USD row with no rate)
    reason: Reason
    trip: object = None  # the trip whose dates hold the row, whatever the reason

    @property
    def date(self):
        return self.transaction.date


@dataclass(frozen=True)
class Totals:
    amount: Decimal  # in CAD; rows with no rate aren't in it
    count: int
    trips: tuple = ()  # the trips holding any of the one-offs, earliest first
    others: int = 0  # how many of the one-offs are in no trip


@dataclass(frozen=True)
class LeftOut:
    """The one-offs a forecast leaves out of its average, or counts back in when the page asked
    to include them (`?one_offs=include`). Forecasts pass `excluded` to the row helpers."""

    items: tuple = ()
    include: bool = False

    @property
    def ids(self):
        return frozenset(i.transaction.pk for i in self.items)

    @property
    def excluded(self):
        """The rows to leave out: none when the page includes them."""
        return frozenset() if self.include else self.ids

    @property
    def totals(self):
        return _totals(self.items)

    @property
    def amount(self):
        return self.totals.amount

    def __bool__(self):
        return bool(self.items)

    @property
    def parts(self):
        """What the one-offs are, for the notice: each trip ("Montreal trip"), then the large
        purchases and the rows the user marked that are in no trip."""
        return self._parts(names=True)

    def _parts(self, names):
        totals = self.totals
        count = len(totals.trips)
        if not names or count > MAX_TRIPS_NAMED:
            parts = [f"{count} trip{'' if count == 1 else 's'}"] if count else []
        else:
            parts = [_trip_label(trip.name) for trip in totals.trips]
        loose = [i for i in self.items if i.trip is None]
        large = sum(1 for i in loose if i.reason.kind != USER)
        marked = len(loose) - large
        if large:
            parts.append(f"{large} large purchase{'' if large == 1 else 's'}")
        if marked:
            parts.append(f"{marked} marked by you")
        return parts

    @property
    def description(self):
        return ", ".join(self.parts)

    @property
    def unnamed(self):
        """The description without trip names ("1 trip, 1 large purchase"): what the AI and
        the stored check-ins and summaries get, since trip names never reach the AI."""
        return ", ".join(self._parts(names=False))


def _trip_label(name):
    return name if name.casefold().rstrip().endswith("trip") else f"{name} trip"


INCLUDE = "include"  # the `one_offs` query value that counts one-offs back in
MAX_TRIPS_NAMED = 3


def wants_included(params):
    """Whether a page's query (`request.GET`) asks to count one-offs (`?one_offs=include`)."""
    return params.get("one_offs") == INCLUDE


def switch_url(request):
    """The page's own URL with the one-off switch flipped, other parameters kept."""
    params = request.GET.copy()
    if wants_included(params):
        params.pop("one_offs")
    else:
        params["one_offs"] = INCLUDE
    query = params.urlencode()
    return f"{request.path}?{query}" if query else request.path


def left_out(user, first, last, include=False):
    """The user's one-offs from `first` to `last` as a LeftOut."""
    return OneOffs.for_user(user, first, last).left_out(include=include)


@dataclass
class Month:
    month: object  # the month's first day
    items: list
    total: Decimal


def _top(row):
    """The top-level category a row's purchase is compared within (None: uncategorized)."""
    category = row.category
    if category is None:
        return None
    return category.parent if category.parent_id else category


def _recurring_keys(user, rows):
    """Merchant keys of the user's recurring charges: those a recurring expense covers, and
    those detection finds a regular run for (unless the user dismissed it). It looks at the
    LOOKBACK_MONTHS up to each merchant's latest charge in `rows`, as the Bills page does, so
    `rows` has to run to today: three even visits to a café in one span aren't a bill when the
    later ones aren't even."""
    from apps.planning import recurring
    from apps.planning.models import RecurringDismissal, RecurringExpense

    keys = set()
    for expense in RecurringExpense.objects.for_user(user):
        keys.update(recurring.expense_keys(expense))
    dismissed = set(
        RecurringDismissal.objects.for_user(user).values_list("merchant_key", flat=True)
    )
    groups = defaultdict(list)
    for row, cad in rows:
        if cad is not None and row.merchant_key:
            groups[row.merchant_key].append(recurring.Charge(row, -row.amount, cad))
    for key, charges in groups.items():
        since = recurring.months_before(charges[-1].date, recurring.LOOKBACK_MONTHS)
        recent = [charge for charge in charges if charge.date >= since]
        if key not in dismissed and recurring.regular_run(recent):
            keys.add(key)
    return keys


class OneOffs:
    """The one-offs among request.user's expenses from `first` to `last`, loaded once."""

    def __init__(self, first, last, rows, recurring_keys, trips=()):
        self.first, self.last = first, last
        self._recurring = recurring_keys
        # Overlapping trips: a day belongs to the one that started first.
        self._trips = sorted(trips, key=lambda t: (t.start_date, t.end_date, t.name))
        # (date, cad, pk) per top-level category id, and for every expense, oldest first.
        self._by_category = defaultdict(list)
        self._every = []
        for row, cad in rows:
            if cad is None:
                continue
            entry = (row.date, cad, row.pk)
            self._every.append(entry)
            top = _top(row)
            if top is not None:
                self._by_category[top.pk].append(entry)
        self._items = {}
        self.kept_in = []  # rows in the span the user said are never one-off, newest first
        for row, cad in rows:
            if not first <= row.date <= last:
                continue
            if row.one_off == OneOff.NO:
                self.kept_in.append(row)
                continue
            trip = self._trip(row.date)
            reason = self._reason(row, cad, trip)
            if reason is not None:
                self._items[row.pk] = Item(row, cad, reason, trip)
        self.kept_in.reverse()

    @classmethod
    def for_user(cls, user, first, last, trips=None):
        """Loads the span's rows; `trips` replaces the user's saved trips (a proposal's preview
        of a trip not saved yet, or one with new dates). They run from far enough before the
        span to today, so whether a merchant is a bill doesn't depend on the span."""
        from apps.planning.recurring import LOOKBACK_MONTHS, months_before

        rows = list(
            Transaction.objects.for_user(user)
            .filter(
                kind=TransactionKind.EXPENSE,
                amount__lt=0,
                date__gte=months_before(first, LOOKBACK_MONTHS),
                date__lte=max(last, timezone.localdate()),
            )
            .select_related("account", "category__parent")
            .order_by("date", "created_at")
        )
        rates = fx.rates_for(r.date for r in rows if r.currency != Currency.CAD)
        rows = [(row, rates.to_cad(-row.amount, row.currency, row.date)) for row in rows]
        if trips is None:
            from apps.planning.models import Trip

            trips = Trip.objects.for_user(user).filter(start_date__lte=last, end_date__gte=first)
        else:
            trips = [t for t in trips if t.start_date <= last and t.end_date >= first]
        return cls(first, last, rows, _recurring_keys(user, rows), list(trips))

    @property
    def trips(self):
        """The user's trips overlapping the span, earliest first."""
        return list(self._trips)

    def _trip(self, day):
        return next((t for t in self._trips if t.start_date <= day <= t.end_date), None)

    def _median(self, entries, row):
        """The median purchase among `entries` in the WINDOW_MONTHS up to the row's date
        (not counting the row itself), with how many there were."""
        from apps.planning.recurring import months_before

        dates = [e[0] for e in entries]
        low = bisect_left(dates, months_before(row.date, WINDOW_MONTHS))
        high = bisect_right(dates, row.date)
        amounts = [cad for _, cad, pk in entries[low:high] if pk != row.pk]
        return (statistics.median(amounts) if amounts else None), len(amounts)

    def _reason(self, row, cad, trip):
        if row.one_off == OneOff.YES:
            return Reason(USER)
        if row.merchant_key in self._recurring:
            return None
        if trip is not None:
            return Reason(TRIP, trip=trip.name)
        if cad is None or cad < MIN_AMOUNT:
            return None
        top = _top(row)
        median, count, name = None, 0, ""
        if top is not None:
            median, count = self._median(self._by_category[top.pk], row)
            name = top.name
        if count < MIN_PURCHASES:
            median, count = self._median(self._every, row)
            name = ""
        if median is None or cad < MULTIPLE * median:
            return None
        multiple = (cad / median).quantize(TENTH, rounding=ROUND_HALF_UP)
        return Reason(LARGE, multiple, name)

    def reason(self, transaction):
        """Why a row in the span is a one-off, or None when it isn't one."""
        item = self._items.get(transaction.pk)
        return item.reason if item else None

    def items(self, first=None, last=None):
        """The one-offs from `first` to `last` (the whole span by default), newest first."""
        first, last = first or self.first, last or self.last
        found = [i for i in self._items.values() if first <= i.date <= last]
        found.sort(key=lambda i: (i.date, i.transaction.created_at), reverse=True)
        return found

    def excluded_ids(self, first=None, last=None):
        return {i.transaction.pk for i in self.items(first, last)}

    def totals(self, first=None, last=None):
        return _totals(self.items(first, last))

    def left_out(self, first=None, last=None, include=False):
        """The one-offs from `first` to `last` as a forecast's LeftOut."""
        return LeftOut(tuple(self.items(first, last)), include)

    def trip_totals(self, trip):
        """The one-offs in `trip`'s dates (within the span) that it holds."""
        return _totals([i for i in self.items() if i.trip is not None and i.trip.pk == trip.pk])

    def by_month(self):
        """The span's one-offs grouped by month, newest month first, with each month's total."""
        months = {}
        for item in self.items():
            key = item.date.replace(day=1)
            months.setdefault(key, []).append(item)
        return [
            Month(key, items, sum((i.cad for i in items if i.cad is not None), ZERO))
            for key, items in months.items()
        ]


def _totals(items):
    amount = sum((i.cad for i in items if i.cad is not None), ZERO)
    trips = {i.trip.pk: i.trip for i in items if i.trip is not None}
    ordered = sorted(trips.values(), key=lambda t: (t.start_date, t.end_date, t.name))
    others = sum(1 for i in items if i.trip is None)
    return Totals(amount, len(items), tuple(ordered), others)
