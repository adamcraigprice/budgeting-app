"""USD to CAD conversion at the Bank of Canada daily rate (Valet API, FXUSDCAD series, no key).

Rates arrive from the `fx_rates` daily cron job and, on demand, from `ensure_rates` when a page
needs dates the table doesn't cover yet. A date converts at its own rate or the nearest earlier
one (weekends and holidays have none). Amounts convert row by row, rounded half up to the cent,
and are summed afterwards. When no rate is known (Valet unreachable and nothing earlier stored),
conversion gives None and callers leave the row out and count it."""

import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from bisect import bisect_right
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.core.cache import cache
from django.db.models import Max, Min
from django.utils import timezone

from .cron import register_global
from .models import ExchangeRate
from .money import Currency

logger = logging.getLogger(__name__)

SERIES = "FXUSDCAD"
VALET_URL = f"https://www.bankofcanada.ca/valet/observations/{SERIES}/json"
TIMEOUT = 5  # seconds; a page waits at most this long for Valet
# Valet's series starts on 2017-01-03; nothing earlier is worth asking for.
SERIES_START = date(2017, 1, 3)
# A long weekend leaves up to 4 days without a rate, so a range's first day is looked up from a
# week back.
LOOKBACK = timedelta(days=7)
# The cron job's first run reads two years, matching Plaid's history.
FIRST_FETCH = timedelta(days=730)
# A gap already asked for (answered or not) isn't asked for again within the hour: weekends,
# holidays and today before the rate is published (about 16:30 Eastern) have nothing to give.
RETRY_AFTER = 60 * 60
# Bounds that catch a garbled value; USD/CAD has stayed near 1.0-1.5.
MIN_RATE, MAX_RATE = Decimal("0.5"), Decimal("3")
CENT = Decimal("0.01")


class RatesUnavailable(Exception):
    """Valet didn't answer, or answered with something unreadable."""


def _get(url):
    """The response body for `url` (the one place that reaches the network; tests replace it)."""
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT) as response:
            return response.read()
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise RatesUnavailable from error


def fetch_rates(start, end):
    """{date: rate} from Valet for `start` to `end`. Missing or out-of-range values are skipped."""
    query = urllib.parse.urlencode({"start_date": start.isoformat(), "end_date": end.isoformat()})
    try:
        observations = json.loads(_get(f"{VALET_URL}?{query}"))["observations"]
    except (ValueError, KeyError, TypeError) as error:
        raise RatesUnavailable from error
    rates = {}
    for observation in observations if isinstance(observations, list) else []:
        try:
            day = date.fromisoformat(observation["d"])
            rate = Decimal(observation[SERIES]["v"])
        except (KeyError, TypeError, ValueError, InvalidOperation):
            continue
        if MIN_RATE <= rate <= MAX_RATE:
            rates[day] = rate.quantize(Decimal("0.000001"))
    return rates


def store_rates(rates):
    """Saves {date: rate}, replacing a stored rate for the same date. Returns how many."""
    ExchangeRate.objects.bulk_create(
        [ExchangeRate(date=day, rate=rate) for day, rate in rates.items()],
        update_conflicts=True,
        unique_fields=["date"],
        update_fields=["rate", "updated_at"],
    )
    return len(rates)


def update_rates(today=None):
    """The daily job: reads from a week before the newest stored rate (two years back on the
    first run) to today. Raises RatesUnavailable, so the cron counts a failed run."""
    today = today or timezone.localdate()
    latest = ExchangeRate.objects.aggregate(latest=Max("date"))["latest"]
    start = latest - LOOKBACK if latest else today - FIRST_FETCH
    return store_rates(fetch_rates(max(start, SERIES_START), today))


def ensure_rates(start, end, today=None):
    """Fetches only what the table is missing for `start` to `end`: a rate on or before `start`
    when it has none (from a week earlier, to cover a weekend), and the days after its newest
    rate. Never raises: when Valet is down the stored rates
    are used, and the same gap isn't asked for again for an hour."""
    today = today or timezone.localdate()
    end = min(end, today)
    start = max(start, SERIES_START)
    if start > end:
        return
    stored = ExchangeRate.objects.aggregate(first=Min("date"), last=Max("date"))
    if stored["first"] is None:
        gaps = [(start - LOOKBACK, end)]
    else:
        gaps = []
        if start < stored["first"]:
            gaps.append((start - LOOKBACK, min(end, stored["first"] - timedelta(days=1))))
        if end > stored["last"]:
            gaps.append((stored["last"] + timedelta(days=1), end))
    for first, last in gaps:
        first = max(first, SERIES_START)
        key = f"fx:asked:{first.isoformat()}:{last.isoformat()}"
        if not cache.add(key, True, RETRY_AFTER):
            continue
        try:
            store_rates(fetch_rates(first, last))
        except RatesUnavailable:
            # No detail: the error could carry the proxy's or the URL's text.
            logger.warning("Bank of Canada rates unavailable for %s to %s", first, last)


class RateTable:
    """The rates needed for days from `start` to `end`, read in one query: the nearest rate on
    or before `start`, and every rate up to `end`."""

    def __init__(self, start=None, end=None):
        self.start, self.end = start, end
        self._days, self._rates = [], []
        if start is None:
            return
        first = (
            ExchangeRate.objects.filter(date__lte=start)
            .order_by("-date")
            .values_list("date", flat=True)
            .first()
        )
        rows = ExchangeRate.objects.filter(date__gte=first or start, date__lte=end)
        for day, rate in rows.order_by("date").values_list("date", "rate"):
            self._days.append(day)
            self._rates.append(rate)

    def rate(self, day):
        """The rate on `day` or the nearest earlier date, or None when there's none."""
        if self.start is None:
            return None
        if not self.start <= day <= self.end:
            raise ValueError("The day is outside this table's range.")
        index = bisect_right(self._days, day)
        return self._rates[index - 1] if index else None

    def to_cad(self, amount, currency, day):
        """`amount` in CAD at the rate for `day`, rounded half up to the cent; None when a USD
        amount has no rate."""
        if currency == Currency.CAD:
            return amount
        rate = self.rate(day)
        if rate is None:
            return None
        return (amount * rate).quantize(CENT, rounding=ROUND_HALF_UP)


def rates_for(days, fetch=True):
    """A RateTable covering every day in `days` (the dates of non-CAD amounts), after fetching
    missing rates unless `fetch` is False. No days means no lookups and no fetch."""
    days = list(days)
    if not days:
        return RateTable()
    start, end = min(days), max(days)
    if fetch:
        ensure_rates(start, end)
    return RateTable(start, end)


def to_cad(amount, currency, day):
    """One amount in CAD at the Bank of Canada rate for `day` (or the nearest earlier one)."""
    if currency == Currency.CAD:
        return amount
    return rates_for([day]).to_cad(amount, currency, day)


@register_global("fx_rates")
def fx_rates(budget):
    """Daily cron job (registered from CoreConfig.ready()): stores the newest rates once per run."""
    update_rates()
