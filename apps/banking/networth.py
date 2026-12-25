"""Net worth in CAD: every active account marked "include in net worth", at its newest balance on
or before a date. Debt balances are the positive amount owed and are subtracted. A USD balance
counts at the Bank of Canada rate for the date being valued (`core.fx`), so a balance last
recorded in June is worth today's CAD on today's net worth; one with no rate yet is left out and
counted, so the page can say so. Archived accounts count nowhere, past months included.

Allocation splits the investment accounts by what they hold: each account's newest holdings
snapshot by security type (CAD at the snapshot's date, as the account page shows it), and an
investment account with no holdings (manual accounts are balance-only) as one "Balance only"
slice at its balance. All sums are Decimal, in Python."""

from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from apps.core import fx
from apps.core.money import Currency

from .models import (
    INVESTMENT_GROUPS,
    Account,
    AccountGroup,
    BalanceSnapshot,
    HoldingSnapshot,
    SecurityType,
)

ZERO = Decimal("0.00")

# Chart colours (palette names that static/js/charts.js knows).
GROUP_COLORS = {
    AccountGroup.CASH: "teal",
    AccountGroup.REGISTERED: "blue",
    AccountGroup.NON_REGISTERED: "purple",
    AccountGroup.DEBT: "red",
}
TYPE_COLORS = {
    SecurityType.EQUITY: "blue",
    SecurityType.ETF: "indigo",
    SecurityType.MUTUAL_FUND: "purple",
    SecurityType.FIXED_INCOME: "teal",
    SecurityType.CASH: "green",
    SecurityType.CRYPTO: "amber",
    SecurityType.DERIVATIVE: "pink",
    SecurityType.OTHER: "slate",
}
BALANCE_ONLY = "Balance only"
BALANCE_ONLY_COLOR = "none"


@dataclass
class AccountLine:
    account: Account
    balance: Decimal | None  # in the account's currency; None before its first balance
    balance_date: object = None
    cad: Decimal | None = None  # None with no balance, or a USD balance with no rate

    @property
    def signed_cad(self):
        """What the account adds to net worth (debt subtracts)."""
        return -self.cad if self.account.is_debt else self.cad


@dataclass
class GroupLine:
    group: str
    label: str
    total: Decimal  # CAD; for debt, the amount owed
    accounts: list

    @property
    def signed_total(self):
        """What the group adds to net worth: a card paid past what was owed adds to it."""
        return -self.total if self.group == AccountGroup.DEBT else self.total


@dataclass
class Summary:
    """Net worth on `day`: the total, each group and each account."""

    day: object
    total: Decimal = ZERO
    assets: Decimal = ZERO
    debt: Decimal = ZERO
    groups: list = field(default_factory=list)
    unconverted: int = 0

    @property
    def has_data(self):
        return any(line.balance is not None for group in self.groups for line in group.accounts)

    @property
    def missing(self):
        """The accounts the total leaves out because they have no balance yet."""
        lines = (line for group in self.groups for line in group.accounts)
        return [line.account for line in lines if line.balance is None]


@dataclass
class Series:
    name: str
    color: str
    amounts: list


@dataclass
class NetWorthOverTime:
    """Net worth at the end of each month (today for the current month). A month before any
    included account has a balance has no net worth (None)."""

    spans: list
    days: list
    net_worth: list = field(default_factory=list)
    series: list = field(default_factory=list)  # one per group; debt drawn below zero
    unconverted: int = 0

    @property
    def has_data(self):
        return any(value is not None for value in self.net_worth)


@dataclass
class Part:
    name: str
    color: str
    amount: Decimal
    share: Decimal  # percent of the total, one decimal place


@dataclass
class Allocation:
    day: object
    total: Decimal = ZERO
    parts: list = field(default_factory=list)
    unconverted: int = 0


def included_accounts(user):
    return Account.objects.for_user(user).filter(archived=False, include_in_net_worth=True)


def summary(user, day):
    """Net worth on `day`, with each group's total and each account's balance (accounts sorted
    by name in each group, groups in AccountGroup order)."""
    accounts = list(included_accounts(user))
    history = _history(user, accounts, day)
    rates = _rates(accounts, history, [day])
    result = Summary(day)
    by_group = defaultdict(list)
    for account in accounts:
        found = _balance_on(history.get(account.pk, ([], [])), day)
        line = AccountLine(account, *found) if found else AccountLine(account, None)
        if line.balance is not None:
            line.cad = rates.to_cad(line.balance, account.currency, day)
            if line.cad is None:
                result.unconverted += 1
            elif account.is_debt:
                result.debt += line.cad
            else:
                result.assets += line.cad
        by_group[account.group].append(line)
    result.total = result.assets - result.debt
    for group, label in AccountGroup.choices:
        if by_group[group]:
            lines = sorted(by_group[group], key=lambda line: line.account.name.casefold())
            total = sum((line.cad for line in lines if line.cad is not None), ZERO)
            result.groups.append(GroupLine(group, label, total, lines))
    return result


def over_time(user, spans, today):
    """Net worth and each group's total at the end of each span in `spans` (oldest first), or
    `today` for a span that holds it. Spans after today are left out."""
    spans = [span for span in spans if span.start <= today]
    days = [min(span.end, today) for span in spans]
    result = NetWorthOverTime(spans, days)
    if not days:
        return result
    accounts = list(included_accounts(user))
    history = _history(user, accounts, days[-1])
    rates = _rates(accounts, history, days)
    totals = {group: [ZERO] * len(days) for group in AccountGroup.values}
    for index, day in enumerate(days):
        known = False
        for account in accounts:
            found = _balance_on(history.get(account.pk, ([], [])), day)
            if not found:
                continue
            cad = rates.to_cad(found[0], account.currency, day)
            if cad is None:
                result.unconverted += 1
                continue
            known = True
            totals[account.group][index] += cad
        debt = totals[AccountGroup.DEBT][index]
        assets = sum(totals[group][index] for group in AccountGroup.values) - debt
        result.net_worth.append(assets - debt if known else None)
    for group, label in AccountGroup.choices:
        if any(account.group == group for account in accounts):
            amounts = totals[group]
            if group == AccountGroup.DEBT:
                amounts = [-amount for amount in amounts]
            result.series.append(Series(label, GROUP_COLORS[group], amounts))
    return result


def allocation(user, day):
    """What the included investment accounts hold on `day`, by security type, largest first."""
    accounts = [a for a in included_accounts(user) if a.group in INVESTMENT_GROUPS]
    result = Allocation(day)
    holdings = []  # (date, value, currency, type)
    balance_only = []  # accounts with no holdings snapshot by `day`
    for account in accounts:
        latest = (
            account.holdings.filter(date__lte=day)
            .order_by("-date")
            .values_list("date", flat=True)
            .first()
        )
        if latest is None:
            balance_only.append(account)
            continue
        rows = HoldingSnapshot.objects.filter(account=account, date=latest).values_list(
            "value", "currency", "security__type", "security__is_cash_equivalent"
        )
        for value, currency, kind, is_cash in rows:
            holdings.append((latest, value, currency, SecurityType.CASH if is_cash else kind))
    history = _history(user, balance_only, day)
    balances = []
    for account in balance_only:
        found = _balance_on(history.get(account.pk, ([], [])), day)
        if found:
            balances.append((day, found[0], account.currency, None))

    rows = holdings + balances
    rates = fx.rates_for(d for d, _value, currency, _kind in rows if currency != Currency.CAD)
    by_kind = defaultdict(lambda: ZERO)
    for when, value, currency, kind in rows:
        cad = rates.to_cad(value, currency, when)
        if cad is None:
            result.unconverted += 1
            continue
        by_kind[kind] += cad
    held = {kind: amount for kind, amount in by_kind.items() if amount > 0}
    result.total = sum(held.values(), ZERO)
    labels = dict(SecurityType.choices)
    for kind, amount in sorted(held.items(), key=lambda item: (-item[1], str(item[0]))):
        name, color = (
            (BALANCE_ONLY, BALANCE_ONLY_COLOR)
            if kind is None
            else (labels[kind], TYPE_COLORS[kind])
        )
        share = (amount * 100 / result.total).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
        result.parts.append(Part(name, color, amount, share))
    return result


def _history(user, accounts, last_day):
    """account id -> ([dates], [balances]) up to `last_day`, oldest first, in one query."""
    history = defaultdict(lambda: ([], []))
    rows = (
        BalanceSnapshot.objects.for_user(user)
        .filter(account__in=accounts, date__lte=last_day)
        .order_by("date")
        .values_list("account_id", "date", "balance")
    )
    for account_id, day, balance in rows:
        dates, balances = history[account_id]
        dates.append(day)
        balances.append(balance)
    return history


def _balance_on(entry, day):
    """(balance, its date) for the newest balance on or before `day`, or None."""
    dates, balances = entry
    index = bisect_right(dates, day)
    return (balances[index - 1], dates[index - 1]) if index else None


def _rates(accounts, history, days):
    """A RateTable for `days` when a non-CAD account has a balance by then, else an empty one."""
    foreign = [a for a in accounts if a.currency != Currency.CAD and a.pk in history]
    if not foreign:
        return fx.rates_for([])
    first = min(history[a.pk][0][0] for a in foreign)
    return fx.rates_for(day for day in days if day >= first)
