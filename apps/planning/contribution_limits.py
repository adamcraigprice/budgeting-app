"""CRA's yearly contribution limits for the contribution room estimates (planning/contributions.py),
versioned by year like tax_tables. Add a year when CRA announces it (usually each November) and
update the tests; a year past the table uses the latest limit and the page says so.

Sources: canada.ca, "The TFSA dollar limit" (2009-2026) and "First Home Savings Account" (FHSA
limits, unchanged since 2023); RRSP overcontribution allowance from "RRSP excess
contributions"; checked 2026-10-26."""

from decimal import Decimal as D

# The TFSA dollar limit added to everyone's room each January 1 (age 18 and resident).
TFSA_ANNUAL_LIMITS = {
    2009: D("5000"),
    2010: D("5000"),
    2011: D("5000"),
    2012: D("5000"),
    2013: D("5500"),
    2014: D("5500"),
    2015: D("10000"),
    2016: D("5500"),
    2017: D("5500"),
    2018: D("5500"),
    2019: D("6000"),
    2020: D("6000"),
    2021: D("6000"),
    2022: D("6000"),
    2023: D("6500"),
    2024: D("7000"),
    2025: D("7000"),
    2026: D("7000"),
}

# FHSA: $8,000 of participation room a year from the year the first FHSA opens, at most $8,000
# of unused room carried into the next year, and $40,000 over a lifetime.
FHSA_FIRST_YEAR = 2023
FHSA_ANNUAL_LIMIT = D("8000")
FHSA_CARRYFORWARD_CAP = D("8000")
FHSA_LIFETIME_LIMIT = D("40000")

# RRSP: CRA taxes the part of an overcontribution above $2,000 at 1% a month.
RRSP_OVERCONTRIBUTION_ALLOWANCE = D("2000")
# Contributions in the first 60 days of a year count toward the year before.
RRSP_FIRST_DAYS = 60

# A near-limit notice when less than this is left.
NEAR_LIMIT = D("500")


def tfsa_limit(year):
    """(the TFSA dollar limit for `year`, whether it is a known one). A year after the table
    uses the latest limit; a year before 2009 had none."""
    if year in TFSA_ANNUAL_LIMITS:
        return TFSA_ANNUAL_LIMITS[year], True
    latest = max(TFSA_ANNUAL_LIMITS)
    if year > latest:
        return TFSA_ANNUAL_LIMITS[latest], False
    return D("0"), True
