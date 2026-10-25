"""Net pay estimates against examples worked by hand from the published tables (the comments
show the working), so a wrong table value or formula shows up as a cents-level mismatch."""

from decimal import Decimal

import pytest

from apps.planning.models import IncomePeriod, TuitionYear
from apps.planning.netpay import NetPay, estimate
from apps.planning.tax_tables import TABLES, table_for


def amounts(e):
    return tuple(
        str(x) for x in (e.cpp, e.cpp2, e.ei, e.federal_tax, e.ontario_tax, e.health_premium, e.net)
    )


def test_60k_in_2026():
    # CPP 56,500 x 5.95% = 3,361.75 (base 2,796.75, enhanced 565 deducted: taxable 59,435).
    # EI 60,000 x 1.63% = 978. Federal 58,523 x 14% + 912 x 20.5% = 8,380.18 less 14% of
    # (16,452 + 1,501 + 2,796.75 + 978) = 3,041.885 -> 5,338.30. Ontario 53,891 x 5.05% +
    # 5,544 x 9.15% = 3,228.7715 less 5.05% of (12,989 + 2,796.75 + 978) -> 2,382.20, no surtax
    # or reduction. Health premium min(600, 450 + 25% x 11,435) = 600.
    assert amounts(estimate(Decimal("60000"), 2026)) == (
        "3361.75", "0.00", "978.00", "5338.30", "2382.20", "600.00", "47339.75"
    )  # fmt: skip


def test_250k_in_2026_hits_every_ceiling_surtax_and_the_smaller_bpa():
    # CPP max 4,230.45 (enhanced 711), CPP2 max 416, EI max 1,123.07: taxable 248,873.
    # Federal brackets 56,488.50; BPA 16,452 - 1,623 x 67,433 / 77,042 = 15,031.43;
    # credits 14% x 21,174.95 = 2,964.49 -> 53,524.01. Ontario brackets 24,675.68 less
    # 890.39 = 23,785.29; surtax 20% x 17,967.29 + 36% x 16,339.29 = 9,475.60 -> 33,260.89.
    # Health premium 900.
    assert amounts(estimate(Decimal("250000"), 2026)) == (
        "4230.45", "416.00", "1123.07", "53524.01", "33260.89", "900.00", "156545.58"
    )  # fmt: skip


def test_low_income_pays_no_income_tax():
    # Federal credits exceed the tax; Ontario's 54.65 is wiped out by the tax reduction
    # (2 x 300 - 54.65 > 54.65); taxable 14,885 is under the health premium's 20,000.
    assert amounts(estimate(Decimal("15000"), 2026)) == (
        "684.25", "0.00", "244.50", "0.00", "0.00", "0.00", "14071.25"
    )  # fmt: skip


def test_20k_in_2026():
    # CPP 981.75 (enhanced 165), EI 326, taxable 19,835. Federal 2,776.90 - 2,673.405 = 103.50.
    # Ontario 288.01 is cancelled by the tax reduction; no health premium under 20,000.
    assert amounts(estimate(Decimal("20000"), 2026)) == (
        "981.75", "0.00", "326.00", "103.50", "0.00", "0.00", "18588.75"
    )  # fmt: skip


def test_50k_in_2025_uses_the_blended_14_5_rate():
    # CPP 46,500 x 5.95% = 2,766.75 (enhanced 465), EI 50,000 x 1.64% = 820, taxable 49,535.
    # Federal 49,535 x 14.5% = 7,182.575 less 14.5% x 20,721.75 = 3,004.654 -> 4,177.92.
    # Ontario 2,501.5175 less 5.05% x 15,868.75 -> 1,700.15. Health premium 600.
    assert amounts(estimate(Decimal("50000"), 2025)) == (
        "2766.75", "0.00", "820.00", "4177.92", "1700.15", "600.00", "39935.18"
    )  # fmt: skip


def test_tuition_lowers_federal_tax_and_the_rest_carries_forward():
    # 40,000 in 2026: federal tax before tuition 2,691.255, which 19,223.25 of tuition clears.
    some = estimate(Decimal("40000"), 2026, Decimal("8000"))
    assert (some.federal_tax, some.tuition_used, some.tuition_carried) == (
        Decimal("1571.26"),
        Decimal("8000.00"),
        Decimal("0.00"),
    )
    plenty = estimate(Decimal("40000"), 2026, Decimal("25000"))
    assert (plenty.federal_tax, plenty.tuition_used, plenty.tuition_carried) == (
        Decimal("0.00"),
        Decimal("19223.25"),
        Decimal("5776.75"),
    )
    assert plenty.ontario_tax == some.ontario_tax == Decimal("1221.46")  # no Ontario credit


def test_no_income_is_all_zero():
    e = estimate(Decimal("0"), 2026, Decimal("500"))
    assert e.net == e.deductions == Decimal("0")
    assert e.ratio == 1 and e.average_rate == 0 and e.tuition_carried == Decimal("500.00")


def test_years_without_a_table_use_the_nearest():
    assert table_for(2031).year == max(TABLES) and table_for(1999).year == min(TABLES)
    later = estimate(Decimal("60000"), 2031)
    assert later.uses_other_year and later.net == estimate(Decimal("60000"), max(TABLES)).net
    assert not estimate(Decimal("60000"), 2026).uses_other_year


@pytest.mark.parametrize("year", sorted(TABLES))
def test_tables_are_consistent(year):
    table = TABLES[year]
    assert table.year == year
    for brackets in (table.federal_brackets, table.ontario_brackets):
        tops = [b.up_to for b in brackets]
        assert tops[-1] is None and tops[:-1] == sorted(tops[:-1])
        assert [b.rate for b in brackets] == sorted(b.rate for b in brackets)
    assert table.federal_credit_rate == table.federal_brackets[0].rate
    assert table.ontario_credit_rate == table.ontario_brackets[0].rate
    assert table.federal_bpa_min < table.federal_bpa_max
    assert table.cpp_exemption < table.ympe < table.yampe


def test_net_pay_taxes_a_years_gross_periods_together(alice):
    IncomePeriod.objects.create(
        user=alice, label="Co-op", amount="10000", basis="gross",
        start_date="2026-01-01", end_date="2026-04-30",
    )  # fmt: skip
    IncomePeriod.objects.create(
        user=alice, label="Part-time", amount="5000", basis="gross",
        frequency="once", start_date="2026-09-15",
    )  # fmt: skip
    IncomePeriod.objects.create(user=alice, label="Allowance", amount="999", basis="net")
    net_pay = NetPay(alice)
    assert net_pay.gross_for(2026) == Decimal("45000.00")
    assert net_pay.year(2026).net == estimate(Decimal("45000"), 2026).net
    assert net_pay.gross_for(2027) == 0
    ratio = net_pay.year(2026).ratio
    assert net_pay.net_of(Decimal("10000"), 2026) == (Decimal("10000") * ratio).quantize(
        Decimal("0.01")
    )


def test_tuition_carries_forward_across_years(alice, bob):
    IncomePeriod.objects.create(
        user=alice, label="Co-op", amount="10000", basis="gross",
        start_date="2026-01-01", end_date="2026-04-30",
    )  # fmt: skip
    TuitionYear.objects.create(user=alice, year=2025, tuition="7000")  # no 2025 income
    TuitionYear.objects.create(user=alice, year=2026, tuition="20000")
    TuitionYear.objects.create(user=bob, year=2026, tuition="99999")
    net_pay = NetPay(alice)
    assert net_pay.year(2025).tuition_carried == Decimal("7000.00")
    year = net_pay.year(2026)
    expected = estimate(Decimal("40000"), 2026, Decimal("27000"))
    assert year.tuition_available == Decimal("27000.00") and year.net == expected.net
    assert net_pay.year(2027).tuition_available == expected.tuition_carried == Decimal("7776.75")


def test_carried_forward_from_the_notice_of_assessment_wins(alice):
    TuitionYear.objects.create(user=alice, year=2025, tuition="7000")
    TuitionYear.objects.create(user=alice, year=2026, tuition="1000", carried_forward="500")
    assert NetPay(alice).year(2026).tuition_available == Decimal("1500.00")
