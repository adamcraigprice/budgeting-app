"""core.fx: reading Valet, filling gaps on demand, the nearest earlier rate and CAD rounding.
No test reaches the Bank of Canada: `fx._get` is replaced (conftest refuses it by default)."""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from apps.core import cron, fx
from apps.core.models import ExchangeRate
from apps.core.timebudget import TimeBudget

FIXTURE = Path(__file__).parent / "fixtures" / "valet_fxusdcad.json"  # a real answer, 15-23 Oct
TODAY = date(2026, 10, 24)
REAL_GET = fx._get  # taken at import, before conftest replaces it for each test

pytestmark = pytest.mark.django_db


@pytest.fixture
def valet(monkeypatch):
    """Answers from the fixture, filtered to the asked dates, and records each (start, end)."""
    asked = []
    observations = json.loads(FIXTURE.read_text())["observations"]

    def get(url):
        query = parse_qs(urlparse(url).query)
        start = date.fromisoformat(query["start_date"][0])
        end = date.fromisoformat(query["end_date"][0])
        asked.append((start, end))
        rows = [o for o in observations if start <= date.fromisoformat(o["d"]) <= end]
        return json.dumps({"observations": rows}).encode()

    monkeypatch.setattr(fx, "_get", get)
    return asked


def answer(monkeypatch, body):
    monkeypatch.setattr(fx, "_get", lambda url: body)


def stored():
    return dict(ExchangeRate.objects.values_list("date", "rate"))


# --- Reading Valet ---


def test_fetch_rates_reads_the_series(valet):
    rates = fx.fetch_rates(date(2026, 10, 15), date(2026, 10, 19))
    assert rates == {
        date(2026, 10, 15): Decimal("1.4196"),
        date(2026, 10, 16): Decimal("1.4154"),
        date(2026, 10, 19): Decimal("1.4097"),
    }
    assert valet == [(date(2026, 10, 15), date(2026, 10, 19))]


def test_fetch_rates_skips_missing_and_garbled_values(monkeypatch):
    body = {
        "observations": [
            {"d": "2026-10-01", "FXUSDCAD": {"v": "1.3800"}},
            {"d": "2026-10-02", "FXUSDCAD": {"v": ""}},
            {"d": "2026-10-03"},
            {"d": "not a date", "FXUSDCAD": {"v": "1.38"}},
            {"d": "2026-10-04", "FXUSDCAD": {"v": "138"}},  # out of range
            {"d": "2026-10-05", "FXUSDCAD": {"v": "-1"}},
            "junk",
        ]
    }
    answer(monkeypatch, json.dumps(body).encode())
    assert fx.fetch_rates(date(2026, 10, 1), date(2026, 10, 5)) == {
        date(2026, 10, 1): Decimal("1.3800")
    }


@pytest.mark.parametrize("body", [b"<html>down</html>", b"{}", b'{"observations": 3}', b"[]"])
def test_an_unreadable_answer_is_unavailable_or_empty(monkeypatch, body):
    answer(monkeypatch, body)
    try:
        assert fx.fetch_rates(date(2026, 10, 1), date(2026, 10, 5)) == {}
    except fx.RatesUnavailable:
        pass


def test_a_network_error_is_unavailable(monkeypatch):
    def fail(url, timeout):
        raise OSError("proxy said no")

    monkeypatch.setattr("urllib.request.urlopen", fail)
    with pytest.raises(fx.RatesUnavailable):
        REAL_GET(fx.VALET_URL)


def test_store_rates_replaces_a_date(usd_rates):
    usd_rates({date(2026, 10, 1): "1.30"})
    fx.store_rates({date(2026, 10, 1): Decimal("1.31"), date(2026, 10, 2): Decimal("1.32")})
    assert stored() == {date(2026, 10, 1): Decimal("1.31"), date(2026, 10, 2): Decimal("1.32")}


# --- ensure_rates (on demand) ---


def test_an_empty_table_fetches_the_range_from_a_week_earlier(valet):
    fx.ensure_rates(date(2026, 10, 19), date(2026, 10, 23), today=TODAY)
    assert valet == [(date(2026, 10, 12), date(2026, 10, 23))]
    assert len(stored()) == 7


def test_nothing_is_fetched_when_the_table_covers_the_range(valet, usd_rates):
    usd_rates({date(2026, 10, 15): "1.42", date(2026, 10, 21): "1.40"})
    fx.ensure_rates(date(2026, 10, 16), date(2026, 10, 21), today=TODAY)
    assert valet == []


def test_days_after_the_newest_rate_are_fetched(valet, usd_rates):
    # The dashboard stored rates up to 20 October; the accounts page needs 22 October.
    usd_rates({date(2026, 10, 15): "1.42", date(2026, 10, 20): "1.4054"})
    fx.ensure_rates(date(2026, 10, 22), date(2026, 10, 22), today=TODAY)
    assert valet == [(date(2026, 10, 21), date(2026, 10, 22))]
    assert stored()[date(2026, 10, 22)] == Decimal("1.4021")


def test_a_weekend_gap_with_no_rate_is_asked_for_once_an_hour(valet, usd_rates):
    usd_rates({date(2026, 10, 23): "1.3993"})  # Friday
    fx.ensure_rates(date(2026, 10, 24), date(2026, 10, 24), today=TODAY)  # Saturday
    fx.ensure_rates(date(2026, 10, 24), date(2026, 10, 24), today=TODAY)
    assert valet == [(date(2026, 10, 24), date(2026, 10, 24))]


def test_a_start_before_the_oldest_rate_fetches_back_from_a_week_earlier(valet, usd_rates):
    usd_rates({date(2026, 10, 21): "1.40"})
    fx.ensure_rates(date(2026, 10, 19), date(2026, 10, 21), today=TODAY)
    assert valet == [(date(2026, 10, 12), date(2026, 10, 20))]


def test_the_future_is_never_asked_for(valet):
    fx.ensure_rates(date(2026, 11, 1), date(2026, 11, 5), today=TODAY)
    assert valet == []
    fx.ensure_rates(date(2026, 10, 20), date(2026, 12, 1), today=TODAY)
    assert valet == [(date(2026, 10, 13), TODAY)]


def test_dates_before_the_series_are_not_asked_for(valet):
    fx.ensure_rates(date(2016, 1, 1), date(2016, 12, 31), today=TODAY)
    assert valet == []


def test_a_gap_is_asked_for_once_an_hour_even_when_valet_is_down(monkeypatch, caplog):
    calls = []

    def down(url):
        calls.append(url)
        raise fx.RatesUnavailable("secret proxy detail")

    monkeypatch.setattr(fx, "_get", down)
    fx.ensure_rates(date(2026, 10, 19), date(2026, 10, 23), today=TODAY)
    fx.ensure_rates(date(2026, 10, 19), date(2026, 10, 23), today=TODAY)
    assert len(calls) == 1
    assert stored() == {}
    assert "secret proxy detail" not in caplog.text


# --- RateTable and to_cad ---


def test_a_day_uses_its_rate_or_the_nearest_earlier_one(usd_rates):
    usd_rates({date(2026, 10, 9): "1.40", date(2026, 10, 13): "1.35", date(2026, 10, 20): "1.30"})
    table = fx.RateTable(date(2026, 10, 10), date(2026, 10, 19))
    assert table.rate(date(2026, 10, 10)) == Decimal("1.40")  # Saturday: Friday's rate
    assert table.rate(date(2026, 10, 12)) == Decimal("1.40")  # Thanksgiving
    assert table.rate(date(2026, 10, 13)) == Decimal("1.35")
    assert table.rate(date(2026, 10, 19)) == Decimal("1.35")  # not the later 20 October rate
    with pytest.raises(ValueError):
        table.rate(date(2026, 10, 20))


def test_no_earlier_rate_gives_none(usd_rates):
    usd_rates({date(2026, 10, 13): "1.35"})
    table = fx.RateTable(date(2026, 10, 10), date(2026, 10, 14))
    assert table.rate(date(2026, 10, 12)) is None
    assert table.to_cad(Decimal("5.00"), "USD", date(2026, 10, 12)) is None
    assert table.to_cad(Decimal("5.00"), "USD", date(2026, 10, 14)) == Decimal("6.75")


def test_cad_passes_through_and_usd_rounds_half_up(usd_rates):
    usd_rates({date(2026, 10, 1): "1.3725"})
    table = fx.RateTable(date(2026, 10, 1), date(2026, 10, 1))
    day = date(2026, 10, 1)
    assert table.to_cad(Decimal("12.34"), "CAD", day) == Decimal("12.34")
    assert table.to_cad(Decimal("10.00"), "USD", day) == Decimal("13.73")  # 13.725
    assert table.to_cad(Decimal("-10.00"), "USD", day) == Decimal("-13.73")
    assert table.to_cad(Decimal("0.01"), "USD", day) == Decimal("0.01")


def test_rates_for_no_days_reads_and_fetches_nothing(django_assert_num_queries):
    with django_assert_num_queries(0):
        table = fx.rates_for([])
    assert table.to_cad(Decimal("1.00"), "CAD", date(2026, 10, 1)) == Decimal("1.00")
    assert table.to_cad(Decimal("1.00"), "USD", date(2026, 10, 1)) is None


def test_rates_for_reads_the_whole_range_in_one_table(usd_rates, django_assert_max_num_queries):
    usd_rates({date(2026, 10, 1): "1.40", date(2026, 10, 2): "1.30"})
    table = fx.rates_for([date(2026, 10, 2), date(2026, 10, 1)], fetch=False)
    with django_assert_max_num_queries(0):
        assert table.rate(date(2026, 10, 1)) == Decimal("1.40")
        assert table.rate(date(2026, 10, 2)) == Decimal("1.30")


def test_to_cad_fetches_a_missing_rate(valet):
    assert fx.to_cad(Decimal("100.00"), "USD", date(2026, 10, 18)) == Decimal("141.54")
    assert fx.to_cad(Decimal("100.00"), "CAD", date(2026, 10, 18)) == Decimal("100.00")


# --- The daily job ---


def test_update_rates_reads_two_years_on_the_first_run(valet):
    assert fx.update_rates(today=TODAY) == 7
    assert valet == [(date(2024, 10, 24), TODAY)]


def test_update_rates_reads_from_a_week_before_the_newest_rate(valet, usd_rates):
    usd_rates({date(2026, 10, 20): "1.40"})
    fx.update_rates(today=TODAY)
    assert valet == [(date(2026, 10, 13), TODAY)]
    assert stored()[date(2026, 10, 20)] == Decimal("1.4054")  # Valet's value replaces ours


def test_update_rates_raises_when_valet_is_down(valet_down):
    with pytest.raises(fx.RatesUnavailable):
        fx.update_rates(today=TODAY)


def test_the_fx_job_is_registered_globally():
    assert cron.global_jobs()["fx_rates"] is fx.fx_rates
    assert "fx_rates" not in cron.jobs()


def test_the_daily_run_stores_rates_once_for_all_users(valet, alice, bob):
    result = cron.run_daily(TimeBudget(60), registered={}, registered_global=cron.global_jobs())
    assert result.failures == []
    assert result.jobs == ["fx_rates"]
    assert len(valet) == 1
    assert ExchangeRate.objects.count() > 0


def test_a_failed_fx_run_is_counted_without_detail(valet_down, alice, caplog):
    result = cron.run_daily(TimeBudget(60), registered={}, registered_global=cron.global_jobs())
    assert result.failures == [("fx_rates", None)]
    assert "Cron job fx_rates failed" in caplog.text
