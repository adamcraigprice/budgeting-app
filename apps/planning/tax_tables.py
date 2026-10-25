"""Yearly tax tables for the net pay estimate: federal and Ontario income tax, CPP/CPP2 and EI
for an employee resident in Ontario. One `TaxTable` per year, values as published for that year's
return (not mid-year payroll tables). Add a year by copying the latest and updating every value
from CRA's T4127 (January edition) and Ontario's indexed amounts; tests cover each year.

Sources for 2025 and 2026: CRA T4127 (120th and 122nd editions) as summarised by KPMG, EY,
TaxTips.ca and payroll guides; checked 2026-10-25."""

from dataclasses import dataclass
from decimal import Decimal as D


@dataclass(frozen=True)
class Bracket:
    up_to: D | None  # the top of the bracket; None for the last
    rate: D


@dataclass(frozen=True)
class TaxTable:
    year: int
    # Federal
    federal_brackets: tuple
    federal_credit_rate: D  # the lowest rate, used for non-refundable credits
    # The basic personal amount drops from max to min between the 4th and 5th bracket starts
    federal_bpa_max: D
    federal_bpa_min: D
    canada_employment_amount: D
    # CPP: base rate 4.95% and first additional 1% on earnings over the exemption up to the YMPE,
    # CPP2 on earnings between the YMPE and the YAMPE
    cpp_exemption: D
    ympe: D
    yampe: D
    cpp_base_rate: D
    cpp_first_additional_rate: D
    cpp2_rate: D
    # EI
    ei_max_insurable: D
    ei_rate: D
    # Ontario
    ontario_brackets: tuple
    ontario_credit_rate: D
    ontario_bpa: D
    ontario_surtax: tuple  # (threshold, rate) pairs on basic Ontario tax
    ontario_tax_reduction: (
        D  # the basic reduction amount; the reduction is twice it less Ontario tax
    )
    ontario_health_premium: tuple  # (income over, base, rate, cap) rows, highest first


# The Ontario Health Premium hasn't been indexed since it started in 2004.
HEALTH_PREMIUM = (
    (D("200000"), D("750"), D("0.25"), D("900")),
    (D("72000"), D("600"), D("0.25"), D("750")),
    (D("48000"), D("450"), D("0.25"), D("600")),
    (D("36000"), D("300"), D("0.06"), D("450")),
    (D("20000"), D("0"), D("0.06"), D("300")),
)

ONTARIO_RATES = (D("0.0505"), D("0.0915"), D("0.1116"), D("0.1216"), D("0.1316"))
FEDERAL_UPPER_RATES = (D("0.205"), D("0.26"), D("0.29"), D("0.33"))


def _brackets(thresholds, rates):
    return tuple(
        Bracket(up_to, rate) for up_to, rate in zip((*thresholds, None), rates, strict=True)
    )


CPP_EI_COMMON = dict(
    cpp_exemption=D("3500"),
    cpp_base_rate=D("0.0495"),
    cpp_first_additional_rate=D("0.01"),
    cpp2_rate=D("0.04"),
    ontario_credit_rate=D("0.0505"),
    ontario_health_premium=HEALTH_PREMIUM,
)

TABLES = {
    2025: TaxTable(
        year=2025,
        # The lowest rate dropped from 15% to 14% on July 1, 2025: 14.5% for the year.
        federal_brackets=_brackets(
            (D("57375"), D("114750"), D("177882"), D("253414")),
            (D("0.145"), *FEDERAL_UPPER_RATES),
        ),
        federal_credit_rate=D("0.145"),
        federal_bpa_max=D("16129"),
        federal_bpa_min=D("14538"),
        canada_employment_amount=D("1471"),
        ympe=D("71300"),
        yampe=D("81200"),
        ei_max_insurable=D("65700"),
        ei_rate=D("0.0164"),
        ontario_brackets=_brackets(
            (D("52886"), D("105775"), D("150000"), D("220000")), ONTARIO_RATES
        ),
        ontario_bpa=D("12747"),
        ontario_surtax=((D("5710"), D("0.20")), (D("7307"), D("0.36"))),
        ontario_tax_reduction=D("294"),
        **CPP_EI_COMMON,
    ),
    2026: TaxTable(
        year=2026,
        federal_brackets=_brackets(
            (D("58523"), D("117045"), D("181440"), D("258482")),
            (D("0.14"), *FEDERAL_UPPER_RATES),
        ),
        federal_credit_rate=D("0.14"),
        federal_bpa_max=D("16452"),
        federal_bpa_min=D("14829"),
        canada_employment_amount=D("1501"),
        ympe=D("74600"),
        yampe=D("85000"),
        ei_max_insurable=D("68900"),
        ei_rate=D("0.0163"),
        ontario_brackets=_brackets(
            (D("53891"), D("107785"), D("150000"), D("220000")), ONTARIO_RATES
        ),
        ontario_bpa=D("12989"),
        ontario_surtax=((D("5818"), D("0.20")), (D("7446"), D("0.36"))),
        ontario_tax_reduction=D("300"),
        **CPP_EI_COMMON,
    ),
}


def table_for(year):
    """The table for `year`, or the nearest one there is (the latest for a future year)."""
    if year in TABLES:
        return TABLES[year]
    years = sorted(TABLES)
    return TABLES[years[-1] if year > years[-1] else years[0]]
