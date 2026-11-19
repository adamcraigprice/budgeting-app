"""Investment returns (Milestone 7, docs/features/investment-returns.md): what each investment
account earned on the money put into it, in CAD, from the data the app already has. There are no
market prices, so the value is the account's newest balance or holdings snapshot.

For one account:
- the value is the newest balance, or the newest holdings snapshot when it's later (holdings in
  USD converted at the snapshot date's Bank of Canada rate; a USD balance likewise);
- the money put in and taken out comes from the investment ledger: contributions and deposits,
  withdrawals, cash transfers, and shares transferred in or out at their price. Before the
  ledger's first row, a TFSA, FHSA or RRSP falls back on its transactions' `registered_flow`
  (as `planning.contributions.movements` does). Dividends, interest, fees and tax stay inside
  the account, so they're part of the return, shown on their own;
- returns run from the earliest balance or snapshot before the newest one (its value is the
  opening amount; activity up to that day is inside it), or, with no earlier value, from the
  first activity, assuming the account was empty before it (said in a note);
- the gain is the value less the net amount put in (opening included), and the annual return
  is the money-weighted return (XIRR), shown once there's a year of history.

The total pools every account's flows and values into one XIRR. Money is Decimal throughout.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, localcontext
from functools import cached_property

from django.utils.formats import date_format

from apps.core import fx
from apps.core.money import Currency
from apps.transactions.models import REGISTERED_TYPES, RegisteredFlow, Transaction

from .models import (
    INVESTMENT_GROUPS,
    Account,
    BalanceSnapshot,
    HoldingSnapshot,
    InvestmentTransaction,
    InvestmentType,
)

ZERO = Decimal(0)
CENT = Decimal("0.01")
CONTRIBUTION_SUBTYPES = frozenset({"contribution", "deposit"})
WITHDRAWAL_SUBTYPES = frozenset({"withdrawal"})
INCOME_SUBTYPES = frozenset({"dividend", "interest"})
SPLIT_SUBTYPES = frozenset({"split", "spinoff"})
# An annual return over less than a year mostly magnifies noise.
MIN_DAYS_FOR_ANNUAL = 365
# XIRR search range: -99% to +1,000% a year.
LOW, HIGH = Decimal("-0.99"), Decimal(10)
TOLERANCE = Decimal("0.0000001")


@dataclass
class Flow:
    """Money the owner put in (positive) or took out (negative) on a date, in CAD."""

    date: date
    amount: Decimal


@dataclass
class _Row:
    """One ledger or transaction row, reduced to what the returns need."""

    date: date
    kind: str  # "flow", "income" or "cost"
    amount: Decimal | None  # in `currency`; None for shares moved without a price
    currency: str
    note: str = ""


@dataclass
class AccountReturn:
    account: Account
    start: date | None = None
    end: date | None = None
    opening: Decimal = ZERO  # value on `start`, as money already in
    value: Decimal | None = None  # on `end`
    deposits: Decimal = ZERO  # put in after `start`
    withdrawals: Decimal = ZERO  # taken out after `start`, positive
    income: Decimal = ZERO  # dividends and interest
    costs: Decimal = ZERO  # fees and tax, positive
    flows: list[Flow] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    # Why there's no return at all ("" when there is one).
    missing: str = ""
    from_activity: bool = False  # started at the first activity, assuming an empty account
    value_is_balance: bool = False  # the value is a balance (else a holdings snapshot)

    @property
    def net_invested(self):
        return self.opening + self.deposits - self.withdrawals

    @property
    def gain(self):
        return None if self.value is None else self.value - self.net_invested

    @property
    def gain_percent(self):
        if self.value is None or self.net_invested <= 0:
            return None
        return _percent(self.gain / self.net_invested)

    @cached_property
    def annual(self):
        """Money-weighted annual return in percent, or None (under a year, or unsolvable)."""
        if self.value is None or (self.end - self.start).days < MIN_DAYS_FOR_ANNUAL:
            return None
        rate = xirr(self.cash_flows())
        return None if rate is None else _percent(rate)

    @property
    def short_history(self):
        return self.value is not None and (self.end - self.start).days < MIN_DAYS_FOR_ANNUAL

    def cash_flows(self):
        """(date, amount) from the investor's side: money in is negative, the value positive."""
        rows = [(self.start, -self.opening)] if self.opening else []
        rows += [(flow.date, -flow.amount) for flow in self.flows]
        rows.append((self.end, self.value))
        return rows


@dataclass
class Total:
    accounts: list[AccountReturn]

    @property
    def included(self):
        return [each for each in self.accounts if each.value is not None]

    def _sum(self, attr):
        return sum((getattr(each, attr) for each in self.included), ZERO)

    @property
    def value(self):
        return self._sum("value") if self.included else None

    @property
    def net_invested(self):
        return self._sum("net_invested")

    @property
    def income(self):
        return self._sum("income")

    @property
    def costs(self):
        return self._sum("costs")

    @property
    def gain(self):
        return None if self.value is None else self.value - self.net_invested

    @property
    def gain_percent(self):
        if self.value is None or self.net_invested <= 0:
            return None
        return _percent(self.gain / self.net_invested)

    @property
    def start(self):
        return min((each.start for each in self.included), default=None)

    @property
    def end(self):
        return max((each.end for each in self.included), default=None)

    @cached_property
    def annual(self):
        if self.value is None or (self.end - self.start).days < MIN_DAYS_FOR_ANNUAL:
            return None
        rate = xirr([row for each in self.included for row in each.cash_flows()])
        return None if rate is None else _percent(rate)


def _percent(ratio):
    percent = (ratio * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return percent if percent else abs(percent)  # never "-0.0"


def xirr(cash_flows):
    """The annual rate r with sum(amount / (1 + r) ** (days / 365)) == 0 over (date, amount)
    pairs, by bisection in Decimal; None without both signs or a root in -99%..1,000%."""
    by_day = {}
    for day, amount in cash_flows:
        by_day[day] = by_day.get(day, ZERO) + amount
    flows = sorted((day, amount) for day, amount in by_day.items() if amount)
    if not any(a > 0 for _, a in flows) or not any(a < 0 for _, a in flows):
        return None
    first = flows[0][0]
    with localcontext() as context:
        context.prec = 28
        years = [(Decimal((day - first).days) / 365, amount) for day, amount in flows]

        def npv(rate):
            log = (1 + rate).ln()
            return sum(amount / (log * t).exp() for t, amount in years)

        low, high = LOW, HIGH
        f_low, f_high = npv(low), npv(high)
        if f_low == 0:
            return low
        if (f_low > 0) == (f_high > 0):
            return None
        while high - low > TOLERANCE:
            middle = (low + high) / 2
            f_middle = npv(middle)
            if f_middle == 0:
                return middle
            if (f_middle > 0) == (f_low > 0):
                low, f_low = middle, f_middle
            else:
                high = middle
        return (low + high) / 2


def _ledger_rows(account):
    """The account's investment ledger as _Rows, with its first date (or None)."""
    rows = []
    first = None
    ledger = InvestmentTransaction.objects.filter(account=account).order_by("date")
    for row in ledger:
        first = first or row.date
        subtype = row.subtype
        if row.type == InvestmentType.CASH:
            if subtype in INCOME_SUBTYPES:
                rows.append(_Row(row.date, "income", row.amount, row.currency))
            elif (row.is_contribution or subtype in CONTRIBUTION_SUBTYPES) and row.amount > 0:
                rows.append(_Row(row.date, "flow", row.amount, row.currency))
            elif subtype in WITHDRAWAL_SUBTYPES and row.amount < 0:
                rows.append(_Row(row.date, "flow", row.amount, row.currency))
        elif row.type == InvestmentType.FEE:
            rows.append(_Row(row.date, "cost", row.amount, row.currency))
        elif row.type == InvestmentType.TRANSFER and not (
            subtype in SPLIT_SUBTYPES and not row.amount
        ):
            if row.amount:
                rows.append(_Row(row.date, "flow", row.amount, row.currency))
            elif row.security_id and row.quantity:
                amount = (row.quantity * row.price).quantize(CENT) if row.price else None
                rows.append(
                    _Row(
                        row.date,
                        "flow",
                        amount,
                        row.currency,
                        note=(
                            ""
                            if amount is not None
                            else f"Shares moved {'in' if row.quantity > 0 else 'out'} on "
                            f"{date_format(row.date)} have no price, so they're left out of "
                            "the money put in and taken out."
                        ),
                    )
                )
    return rows, first


def _transaction_rows(account, before):
    """A TFSA, FHSA or RRSP's contributions and withdrawals from its transactions, before the
    ledger's first date (`before`, or all of them when None)."""
    if account.type not in REGISTERED_TYPES:
        return []
    rows = Transaction.objects.filter(account=account).exclude(registered_flow=RegisteredFlow.NONE)
    if before:
        rows = rows.filter(date__lt=before)
    return [
        _Row(
            day,
            "flow",
            abs(amount) if flow == RegisteredFlow.CONTRIBUTION else -abs(amount),
            currency,
        )
        for day, flow, amount, currency in rows.values_list(
            "date", "registered_flow", "amount", "currency"
        )
    ]


def _valuations(account):
    """[(date, [(amount, currency)], is_balance)] of every balance and holdings snapshot date,
    oldest first; on a date with both, the balance (it includes cash a snapshot may leave
    out)."""
    by_day = {}
    for day, amount, currency in HoldingSnapshot.objects.filter(account=account).values_list(
        "date", "value", "currency"
    ):
        by_day.setdefault(day, ([], False))[0].append((amount, currency))
    for day, amount, currency in BalanceSnapshot.objects.filter(account=account).values_list(
        "date", "balance", "currency"
    ):
        by_day[day] = ([(amount, currency)], True)
    return [(day, amounts, is_balance) for day, (amounts, is_balance) in sorted(by_day.items())]


def account_return(account):
    """The account's AccountReturn (with `missing` set when there's none)."""
    result = AccountReturn(account)
    valuations = _valuations(account)
    if not valuations:
        result.missing = "No balance or holdings yet."
        return result
    ledger, ledger_start = _ledger_rows(account)
    rows = _transaction_rows(account, ledger_start) + ledger
    has_flows = any(row.kind == "flow" for row in rows)
    end, end_amounts, result.value_is_balance = valuations[-1]
    if len(valuations) > 1:
        start, start_amounts, _ = valuations[0]
    elif has_flows:
        start, start_amounts = min(row.date for row in rows), []
        result.from_activity = True
    else:
        start, start_amounts = end, []
    if not has_flows and account.type not in REGISTERED_TYPES and not ledger:
        result.missing = (
            "No deposits or withdrawals are recorded for this account, so its growth can't be "
            "told apart from money you added. Import its activity to see returns."
        )
        return result
    if start == end and not result.from_activity:
        result.missing = "Returns need a second balance or some activity to compare with."
        return result

    rates = fx.rates_for(
        [
            day
            for day, amounts, _ in (valuations[0], valuations[-1])
            for _, currency in amounts
            if currency != Currency.CAD
        ]
        + [row.date for row in rows if row.currency != Currency.CAD]
    )

    def cad(amount, currency, day):
        value = rates.to_cad(amount, currency, day)
        if value is None:
            result.notes.append(
                f"No exchange rate for {currency} on {date_format(day)}, so it's left out."
            )
            return ZERO
        return value

    result.start, result.end = start, end
    result.opening = sum((cad(a, c, start) for a, c in start_amounts), ZERO)
    result.value = sum((cad(a, c, end) for a, c in end_amounts), ZERO)
    for row in rows:
        # Activity on the opening day is inside the opening value; after the end, not yet seen.
        if (not result.from_activity and row.date <= start) or row.date > end:
            continue
        if row.note:
            result.notes.append(row.note)
        if row.amount is None:
            continue
        amount = cad(row.amount, row.currency, row.date)
        if row.kind == "income":
            result.income += amount
        elif row.kind == "cost":
            result.costs -= amount
        elif amount > 0:
            result.deposits += amount
            result.flows.append(Flow(row.date, amount))
        elif amount < 0:
            result.withdrawals -= amount
            result.flows.append(Flow(row.date, amount))
    if result.from_activity:
        result.notes.append(
            f"Counted from the first activity on record ({date_format(start)}), assuming the "
            "account was empty before it. Import older activity if it wasn't."
        )
    elif ledger_start and ledger_start < start:
        result.notes.append(
            f"Counted from the first balance on record ({date_format(start)}); activity before "
            "it is part of that opening amount."
        )
    return result


def investment_accounts(user):
    # Names are encrypted, so they're sorted here.
    accounts = Account.objects.for_user(user).filter(archived=False)
    return sorted(
        (account for account in accounts if account.group in INVESTMENT_GROUPS),
        key=lambda account: account.name.casefold(),
    )


def for_user(user):
    """Every active investment account's AccountReturn and their Total."""
    returns = [account_return(account) for account in investment_accounts(user)]
    return Total(returns)
