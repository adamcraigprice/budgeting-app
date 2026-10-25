"""Net pay estimates: income tax, CPP/CPP2 and EI on a calendar year's gross employment income in
Ontario, from the yearly tables in tax_tables.py. It's an estimate, labelled as one everywhere.

A year's gross income periods are taxed together (a 4-month co-op is taxed on what it really
pays that year, not annualized the way payroll withholds), and each payment's net is its gross
times the year's net-to-gross ratio. Credits: the basic personal amounts (the federal one shrinks
at high incomes), CPP base and EI, the Canada employment amount, Ontario's tax reduction, and
federal tuition (Ontario ended its tuition credit in 2017), carried forward when unused. The
enhanced CPP and CPP2 are deductions from income. Side income is taxed like a job. Net income
periods aren't added in, so gross pay is taxed as if it were all the year's taxable income.

Everything is Decimal; each amount is rounded to the cent once, at the end."""

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from .models import Basis, IncomePeriod, TuitionYear
from .tax_tables import table_for

ZERO = Decimal("0")
CENT = Decimal("0.01")


def cents(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass
class Estimate:
    year: int
    table_year: int  # the table used: the latest one for a year not yet published
    gross: Decimal
    cpp: Decimal
    cpp2: Decimal
    ei: Decimal
    federal_tax: Decimal
    ontario_tax: Decimal  # with surtax, after the Ontario tax reduction
    health_premium: Decimal
    tuition_available: Decimal  # carried in plus this year's
    tuition_used: Decimal
    tuition_carried: Decimal  # to next year

    @property
    def uses_other_year(self):
        return self.table_year != self.year

    @property
    def deductions(self):
        return (
            self.cpp
            + self.cpp2
            + self.ei
            + self.federal_tax
            + self.ontario_tax
            + self.health_premium
        )

    @property
    def net(self):
        return self.gross - self.deductions

    @property
    def ratio(self):
        """Net per dollar of gross (1 when there's no gross)."""
        return self.net / self.gross if self.gross else Decimal(1)

    @property
    def average_rate(self):
        """Deductions as a percentage of gross."""
        return cents(self.deductions * 100 / self.gross) if self.gross else ZERO


def _bracket_tax(income, brackets):
    tax, floor = ZERO, ZERO
    for bracket in brackets:
        top = income if bracket.up_to is None else min(income, bracket.up_to)
        if top > floor:
            tax += (top - floor) * bracket.rate
        if bracket.up_to is None or income <= bracket.up_to:
            break
        floor = bracket.up_to
    return tax


def _federal_bpa(table, net_income):
    """Full below the 4th bracket's start, minimum from the 5th, shrinking evenly between."""
    low, high = table.federal_brackets[2].up_to, table.federal_brackets[3].up_to
    if net_income <= low:
        return table.federal_bpa_max
    if net_income >= high:
        return table.federal_bpa_min
    reduction = (table.federal_bpa_max - table.federal_bpa_min) * (net_income - low) / (high - low)
    return table.federal_bpa_max - reduction


def _health_premium(table, taxable):
    for over, base, rate, cap in table.ontario_health_premium:
        if taxable > over:
            return min(cap, base + (taxable - over) * rate)
    return ZERO


def estimate(gross, year, tuition_available=ZERO):
    """The estimate for `gross` employment income in `year`, with `tuition_available` federal
    tuition (this year's plus any carried forward)."""
    table = table_for(year)
    gross, tuition_available = Decimal(gross), Decimal(tuition_available)
    pensionable = max(min(gross, table.ympe) - table.cpp_exemption, ZERO)
    cpp_base = pensionable * table.cpp_base_rate
    cpp_enhanced = pensionable * table.cpp_first_additional_rate
    cpp2 = max(min(gross, table.yampe) - table.ympe, ZERO) * table.cpp2_rate
    ei = min(gross, table.ei_max_insurable) * table.ei_rate
    taxable = max(gross - cpp_enhanced - cpp2, ZERO)

    federal_credits = (
        _federal_bpa(table, taxable) + min(table.canada_employment_amount, gross) + cpp_base + ei
    ) * table.federal_credit_rate
    federal = max(_bracket_tax(taxable, table.federal_brackets) - federal_credits, ZERO)
    # Tuition must be claimed up to what brings federal tax to nil; the rest carries forward.
    tuition_used = min(tuition_available, federal / table.federal_credit_rate)
    federal -= tuition_used * table.federal_credit_rate

    ontario_credits = (table.ontario_bpa + cpp_base + ei) * table.ontario_credit_rate
    ontario = max(_bracket_tax(taxable, table.ontario_brackets) - ontario_credits, ZERO)
    ontario += sum((max(ontario - over, ZERO) * rate for over, rate in table.ontario_surtax), ZERO)
    reduction = max(2 * table.ontario_tax_reduction - ontario, ZERO)
    ontario -= min(reduction, ontario)

    tuition_used = cents(tuition_used)
    return Estimate(
        year=year,
        table_year=table.year,
        gross=cents(gross),
        cpp=cents(cpp_base + cpp_enhanced),
        cpp2=cents(cpp2),
        ei=cents(ei),
        federal_tax=cents(federal),
        ontario_tax=cents(ontario),
        health_premium=cents(_health_premium(table, taxable)),
        tuition_available=cents(tuition_available),
        tuition_used=tuition_used,
        tuition_carried=cents(tuition_available) - tuition_used,
    )


class NetPay:
    """A user's yearly estimates: each year's gross income periods taxed together, with tuition
    carried forward from year to year. Loads once; `incomes` can be passed in to share a query."""

    def __init__(self, user, incomes=None):
        if incomes is None:
            incomes = IncomePeriod.objects.for_user(user)
        self.incomes = [i for i in incomes if i.basis == Basis.GROSS]
        self.tuition = {row.year: row for row in TuitionYear.objects.for_user(user)}
        self._years = {}

    def gross_for(self, year):
        start, end = date(year, 1, 1), date(year, 12, 31)
        return sum((item.total_between(start, end) for item in self.incomes), ZERO)

    def year(self, year):
        if year not in self._years:
            carried_in = ZERO
            if self.tuition and year > min(self.tuition):
                carried_in = self.year(year - 1).tuition_carried
            row = self.tuition.get(year)
            if row is not None and row.carried_forward is not None:
                carried_in = row.carried_forward
            available = carried_in + (row.tuition if row else ZERO)
            self._years[year] = estimate(self.gross_for(year), year, available)
        return self._years[year]

    def net_of(self, amount, year):
        """`amount` of gross pay paid in `year`, after the year's estimated deductions."""
        return cents(amount * self.year(year).ratio)
