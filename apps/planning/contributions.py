"""Contribution room for TFSAs, FHSAs and RRSPs: what CRA allows each year, what went in, what's
left and the warnings. Computed per page view in Decimal; only the user's entered room
(`ContributionRoom`) and the FHSA settings are stored.

Room is per person, so every account of a type is pooled. Money in and out comes from two
places: `Transaction.registered_flow` on rows in TFSA, FHSA and RRSP accounts (manual, imported
or synced), and Plaid's investment activity (`InvestmentTransaction.is_contribution`, and cash
rows of subtype withdrawal). An account with Plaid investment activity counts that from its
first row on, and its transactions only before it, so one movement never counts twice. USD
converts at the Bank of Canada rate on the contribution date; a USD row with no rate is left
out and counted.

Each year's room is the figure the user entered, else an estimate (labelled as one):
- TFSA: last year's room less its contributions, plus last year's withdrawals, plus this year's
  dollar limit; it needs one entered year to start from.
- FHSA: $8,000 plus last year's unused room (at most $8,000, an excess carries as a negative),
  from the year the first FHSA opened (a setting), never past the $40,000 lifetime limit less
  what went in before (contributions before tracking began count in the year before the first
  tracked one, or the opening year).
- RRSP: no estimate; last year's unused room shows as a minimum until the notice of assessment
  figure is entered. A year's RRSP room covers contributions from its 61st day to the 60th day
  of the next year.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from apps.banking.models import Account, AccountType, InvestmentTransaction, InvestmentType
from apps.core import fx
from apps.core.money import Currency
from apps.transactions.models import REGISTERED_TYPES, RegisteredFlow, Transaction
from apps.users.services import settings_for

from .contribution_limits import (
    FHSA_ANNUAL_LIMIT,
    FHSA_CARRYFORWARD_CAP,
    FHSA_FIRST_YEAR,
    FHSA_LIFETIME_LIMIT,
    NEAR_LIMIT,
    RRSP_FIRST_DAYS,
    RRSP_OVERCONTRIBUTION_ALLOWANCE,
    tfsa_limit,
)
from .models import ContributionRoom, RoomKind

ZERO = Decimal("0.00")
FIRST_YEAR = 2009  # TFSAs began in 2009; nothing earlier is shown
KINDS = (RoomKind.TFSA, RoomKind.FHSA, RoomKind.RRSP)
WITHDRAWAL_SUBTYPES = {"withdrawal"}

ENTERED = "entered"
ESTIMATE = "estimate"
MINIMUM = "minimum"

# Warning levels, most serious first.
OVER = "over"
NOTICE = "notice"
NEAR = "near"


def room_year(kind, day):
    """The room year a contribution on `day` counts toward: its calendar year, except an RRSP
    contribution in the first 60 days of a year, which counts toward the year before."""
    if kind == RoomKind.RRSP and day.timetuple().tm_yday <= RRSP_FIRST_DAYS:
        return day.year - 1
    return day.year


def period(kind, year):
    """The first and last day of contributions counting toward `year`'s room."""
    if kind == RoomKind.RRSP:
        return (
            date(year, 1, 1) + timedelta(days=RRSP_FIRST_DAYS),
            date(year + 1, 1, 1) + timedelta(days=RRSP_FIRST_DAYS - 1),
        )
    return date(year, 1, 1), date(year, 12, 31)


def _dollars(amount):
    return f"${amount:,.2f}"


@dataclass(frozen=True)
class Warning:
    level: str  # OVER, NOTICE or NEAR
    text: str


@dataclass
class YearRoom:
    kind: str
    year: int
    room: Decimal | None = None  # None: not known (nothing entered or estimated)
    basis: str | None = None  # ENTERED, ESTIMATE or MINIMUM (RRSP: at least this much)
    entry: ContributionRoom | None = None
    contributed: Decimal = ZERO  # contributions counting toward this year, in CAD
    withdrawn: Decimal = ZERO  # withdrawals in this year, in CAD (TFSA: room next year)
    before_tracking: Decimal = ZERO  # FHSA: the setting's amount, counted in `contributed`
    unconverted: int = 0  # USD rows with no exchange rate, left out
    limit_assumed: bool = False  # TFSA: a year past the limits table took the latest limit

    @property
    def label(self):
        return RoomKind(self.kind).label

    @property
    def left(self):
        return None if self.room is None else self.room - self.contributed

    @property
    def over(self):
        """How far past the room contributions went (positive), or None."""
        left = self.left
        return -left if left is not None and left < 0 else None

    @property
    def is_estimate(self):
        return self.basis in (ESTIMATE, MINIMUM)

    @property
    def period(self):
        return period(self.kind, self.year)

    @property
    def warning(self):
        return warning_for(self)


def warning_for(year_room):
    """The year's warning, or None: TFSA and FHSA warn on any excess, RRSP past CRA's $2,000
    allowance with a softer notice up to it; every kind notes when under $500 is left. An
    RRSP minimum (no notice of assessment figure) only says when contributions pass it."""
    left = year_room.left
    if left is None:
        return None
    label = year_room.label
    suffix = " (estimate)" if year_room.basis == ESTIMATE else ""
    if year_room.kind == RoomKind.RRSP:
        over = -left
        if year_room.basis == MINIMUM:
            if over > 0:
                return Warning(
                    NOTICE,
                    f"{_dollars(over)} past the unused RRSP room the app knows of. Enter the "
                    "deduction limit from your notice of assessment to check.",
                )
            return None
        if over > RRSP_OVERCONTRIBUTION_ALLOWANCE:
            return Warning(
                OVER,
                f"Over your RRSP deduction limit by {_dollars(over)}: "
                f"{_dollars(over - RRSP_OVERCONTRIBUTION_ALLOWANCE)} past the $2,000 CRA "
                "allows. CRA charges 1% a month on that part until you withdraw it or new "
                "room covers it.",
            )
        if over > 0:
            return Warning(
                NOTICE,
                f"{_dollars(over)} over your RRSP deduction limit, within the $2,000 CRA "
                "allows without a penalty. You can't deduct it until you have new room.",
            )
    elif left < 0:
        fix = "withdraw it" if year_room.kind == RoomKind.TFSA else "remove it"
        return Warning(
            OVER,
            f"Over your {label} room by {_dollars(-left)}{suffix}. CRA charges 1% a month on "
            f"the excess until you {fix} or new room covers it.",
        )
    if left < NEAR_LIMIT:
        text = f"Only {_dollars(left)} of {label} room" if left > 0 else f"No {label} room"
        text += " left"
        return Warning(NEAR, f"{text}{suffix}.")
    return None


@dataclass
class KindRoom:
    """One account type: every year shown (oldest first) and this year's room."""

    kind: str
    years: list = field(default_factory=list)
    current: YearRoom | None = None
    has_accounts: bool = False
    opened_year: int | None = None  # FHSA: the setting
    lifetime_contributed: Decimal = ZERO  # FHSA: every contribution, before tracking included

    @property
    def label(self):
        return RoomKind(self.kind).label

    @property
    def shown(self):
        """Worth a section: the user has such an account, entered room or set up an FHSA."""
        return bool(
            self.has_accounts
            or any(y.entry for y in self.years)
            or self.opened_year
            or any(y.contributed or y.withdrawn for y in self.years)
        )

    @property
    def needs(self):
        """What the user could add for this year's figure: "room" (enter CRA's figure),
        "opened_year" (FHSA), or None."""
        current = self.current
        if self.kind == RoomKind.RRSP:
            return None if current.basis == ENTERED else "room"
        if current.room is not None:
            return None
        if self.kind == RoomKind.FHSA and not self.opened_year:
            return "opened_year"
        return "room"

    @property
    def lifetime_left(self):
        return FHSA_LIFETIME_LIMIT - self.lifetime_contributed


@dataclass
class Movement:
    kind: str
    day: date
    flow: str  # RegisteredFlow.CONTRIBUTION or WITHDRAWAL
    amount: Decimal  # in its currency; positive is a contribution or a withdrawal's size
    currency: str


def movements(user):
    """Every contribution and withdrawal in the user's TFSA, FHSA and RRSP accounts."""
    covered = {}
    for account_id, day in (
        InvestmentTransaction.objects.filter(user=user, account__type__in=REGISTERED_TYPES)
        .order_by("account", "date")
        .values_list("account", "date")
    ):
        covered.setdefault(account_id, day)
    rows = []
    transactions = (
        Transaction.objects.filter(user=user, account__type__in=REGISTERED_TYPES)
        .exclude(registered_flow=RegisteredFlow.NONE)
        .values_list("account", "account__type", "date", "registered_flow", "amount", "currency")
    )
    for account_id, kind, day, flow, amount, currency in transactions:
        if account_id in covered and day >= covered[account_id]:
            continue  # Plaid's investment activity covers it
        sign = 1 if flow == RegisteredFlow.CONTRIBUTION else -1
        rows.append(Movement(kind, day, flow, amount * sign, currency))
    investment = InvestmentTransaction.objects.filter(
        user=user, account__type__in=REGISTERED_TYPES
    ).values_list(
        "account__type", "date", "is_contribution", "type", "subtype", "amount", "currency"
    )
    for kind, day, is_contribution, kind_of_row, subtype, amount, currency in investment:
        if is_contribution:
            rows.append(Movement(kind, day, RegisteredFlow.CONTRIBUTION, amount, currency))
        elif kind_of_row == InvestmentType.CASH and subtype in WITHDRAWAL_SUBTYPES and amount < 0:
            rows.append(Movement(kind, day, RegisteredFlow.WITHDRAWAL, -amount, currency))
    return rows


class Book:
    """A user's contribution room for every account type, worked out once per page."""

    def __init__(self, user, today):
        self.user, self.today = user, today
        settings = settings_for(user)
        entries = {(row.kind, row.year): row for row in ContributionRoom.objects.for_user(user)}
        account_types = set(Account.objects.for_user(user).values_list("type", flat=True))
        moves = movements(user)
        rates = fx.rates_for(m.day for m in moves if m.currency != Currency.CAD)
        self.kinds = {}
        for kind in KINDS:
            mine = [m for m in moves if m.kind == kind]
            self.kinds[kind] = self._kind(
                kind, mine, rates, entries, AccountType(kind) in account_types, settings
            )

    # --- building ---

    def _kind(self, kind, moves, rates, entries, has_accounts, settings):
        current_year = room_year(kind, self.today)
        totals = {}
        for move in moves:
            year = (
                room_year(kind, move.day)
                if move.flow == RegisteredFlow.CONTRIBUTION
                else (move.day.year)
            )
            row = totals.setdefault(year, {"in": ZERO, "out": ZERO, "unconverted": 0})
            cad = rates.to_cad(move.amount, move.currency, move.day)
            if cad is None:
                row["unconverted"] += 1
            else:
                row["in" if move.flow == RegisteredFlow.CONTRIBUTION else "out"] += cad
        entry_years = [year for k, year in entries if k == kind]
        opened = settings.fhsa_opened_year if kind == RoomKind.FHSA else None
        known = [*totals, *entry_years, *([opened] if opened else [])]
        floor = FHSA_FIRST_YEAR if kind == RoomKind.FHSA else FIRST_YEAR
        first = max(min([*known, current_year]), floor)
        last = max([*known, current_year])
        result = KindRoom(kind, has_accounts=has_accounts, opened_year=opened)
        before = ZERO
        if kind == RoomKind.FHSA and opened:
            tracking_start = min([year for year in totals if year >= opened] or [current_year])
            lump_year = max(opened, tracking_start - 1)
            before = settings.fhsa_contributed_before or ZERO
        previous = None
        lifetime = ZERO
        for year in range(first, last + 1):
            row = totals.get(year, {})
            room = YearRoom(
                kind,
                year,
                entry=entries.get((kind, year)),
                contributed=row.get("in", ZERO),
                withdrawn=row.get("out", ZERO),
                unconverted=row.get("unconverted", 0),
            )
            if before and year == lump_year:
                room.before_tracking = before
                room.contributed += before
            self._room(room, previous, opened, lifetime)
            lifetime += room.contributed
            result.years.append(room)
            previous = room
        result.current = next(y for y in result.years if y.year == current_year)
        result.lifetime_contributed = lifetime
        return result

    def _room(self, room, previous, opened, lifetime_before):
        """Sets `room.room` and `basis`: the entered figure, else the kind's estimate."""
        if room.entry is not None:
            room.room, room.basis = room.entry.room, ENTERED
            return
        known = previous is not None and previous.room is not None
        if room.kind == RoomKind.TFSA:
            if known:
                limit, is_known = tfsa_limit(room.year)
                room.limit_assumed = not is_known
                room.room = previous.left + previous.withdrawn + limit
                room.basis = ESTIMATE
        elif room.kind == RoomKind.FHSA:
            if not opened or room.year < opened:
                return
            if known and room.year > opened:
                estimate = FHSA_ANNUAL_LIMIT + min(FHSA_CARRYFORWARD_CAP, previous.left)
            else:
                estimate = FHSA_ANNUAL_LIMIT
            room.room = min(estimate, FHSA_LIFETIME_LIMIT - lifetime_before)
            room.basis = ESTIMATE
        elif known:
            room.room, room.basis = previous.left, MINIMUM

    # --- reading ---

    def __getitem__(self, kind):
        return self.kinds[kind]

    @property
    def shown(self):
        return [k for k in self.kinds.values() if k.shown]

    @property
    def warnings(self):
        """This year's warnings, as (KindRoom, Warning), for the kinds shown."""
        return [(k, k.current.warning) for k in self.shown if k.current.warning]

    @property
    def unconverted(self):
        return sum(y.unconverted for k in self.kinds.values() for y in k.years)
