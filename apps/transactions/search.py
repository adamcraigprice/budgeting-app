"""The transactions page's search box: "over $50 in December", "uncategorized last month",
"tim hortons". Read by fixed rules here, never by the AI, so it's instant, works with AI off and
says exactly what it understood (`Search.parts`), each part removable.

- Amounts: "over $50", "under 20 dollars", "at least $100", "$20 to $50", "$14.50". The sign
  doesn't count: $50 finds a $50 purchase and a $50 refund. A bare whole number is a word when a
  name has it ("7 Eleven"), else an amount.
- Days: today, yesterday, this or last week, month or year, "last 30 days", "December",
  "Dec 3", "Dec 2025", "2025", 2026-12-03, "since" or "before" one of those, and "Nov 1 to Nov 30".
  A month without a year is the latest one that has started.
- "income", "expenses", "transfers" and "uncategorized".
- Every other word must be in the merchant's, category's or account's name. "In quotes" is the
  merchant's name only, read as it is (how the app links to a merchant: `exactly`).
"""

import calendar
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.db.models import Q

from apps.core import dates

from .models import TransactionKind, merchant_key

MONTHS = {name.lower(): n for n, name in enumerate(calendar.month_name) if name}
MONTHS |= {name.lower(): n for n, name in enumerate(calendar.month_abbr) if name} | {"sept": 9}
MONTH = "|".join(sorted(MONTHS, key=len, reverse=True))
# At most 12 characters before the cents: more than the amount column holds is no amount.
DIGITS = r"\d[\d,]{0,11}"
UNIT = r"(?:\s?(?:dollars?|bucks|cad)\b)"
MONEY = rf"\$?\s?({DIGITS}(?:\.\d{{1,2}})?){UNIT}?"
WHOLE_NUMBER = re.compile(DIGITS)
DAY = (
    r"(?:today|yesterday|(?:this|last) (?:week|month|year)|last \d{1,3} (?:days|weeks|months)|"
    r"\d{4}-\d{2}(?:-\d{2})?|(?:19|20)\d{2}|"
    rf"(?:{MONTH})\.?(?: (?:19|20)\d{{2}}| \d{{1,2}}(?:st|nd|rd|th)?(?:,? (?:19|20)\d{{2}})?)?)"
)
KINDS = {
    "income": TransactionKind.INCOME,
    "expenses": TransactionKind.EXPENSE,
    "transfers": TransactionKind.TRANSFER,
}
# Words that only join the others ("coffee in December", "at Costco").
JOINING = {"a", "an", "and", "at", "for", "from", "in", "my", "of", "on", "the", "with"}


def _rule(text):
    """A pattern that starts and ends at a word's edge, any case. A full stop may end it, but
    not one inside a number or a name."""
    return re.compile(rf"(?<!\w)(?:{text})(?!\w|-|\.\w)", re.IGNORECASE)


# The most specific first. A bare whole number may be a name's: `Search.filter` decides.
AMOUNT_RULES = (
    ("between", _rule(rf"between {MONEY} and {MONEY}")),
    ("between", _rule(rf"\$\s?({DIGITS}(?:\.\d\d)?)\s?(?:-|–|to)\s?{MONEY}")),
    ("over", _rule(rf"(?:over|above|more than|>)\s?{MONEY}")),
    ("at least", _rule(rf"(?:at least|>=)\s?{MONEY}")),
    ("under", _rule(rf"(?:under|below|less than|<)\s?{MONEY}")),
    ("at most", _rule(rf"(?:at most|up to|<=)\s?{MONEY}")),
    (
        "exactly",
        _rule(rf"\$\s?({DIGITS}(?:\.\d\d)?){UNIT}?|({DIGITS}\.\d\d){UNIT}?|({DIGITS}){UNIT}"),
    ),
)
LOOKUPS = {"over": "gt", "at least": "gte", "under": "lt", "at most": "lte"}
DAY_RULE = _rule(rf"(?:(since|after|before|until|in|on|from)\s+)?({DAY})")
DAYS_RULE = _rule(
    rf"(?:from\s+)?({DAY})(?:\s+(?:to|until|through)\s+|\s?[-–]\s?)({DAY})"
    rf"|between\s+({DAY})\s+and\s+({DAY})"
)
KIND_RULE = _rule(rf"({'|'.join(KINDS)})")
UNCATEGORIZED_RULE = _rule(r"uncategori[sz]ed|no category")
QUOTED_RULE = re.compile(r'["“]([^"“”]+)["”]')


@dataclass
class Part:
    """One thing the search understood: what it says on the page and the words it came from."""

    label: str
    source: str


@dataclass
class Search:
    """`parts` are what was read as more than words; `words` have to match a name."""

    text: str = ""
    parts: list = field(default_factory=list)
    query: Q = field(default_factory=Q)
    words: list = field(default_factory=list)

    def without(self, part):
        """The search's text without one part, for its remove link."""
        return " ".join(self.text.replace(part.source, " ", 1).split())

    def filter(self, transactions, accounts=()):
        """`transactions` that match. `accounts` are the user's own: their names are encrypted,
        so a word is looked for in them here, not in the database. A whole number that's in none
        of their names is the amount someone remembers, and becomes a part."""
        query, words = self.query, []
        for word in self.words:
            named = [a.pk for a in accounts if word.casefold() in a.name.casefold()]
            in_a_name = (
                Q(merchant_key__contains=word.casefold())
                | Q(category__name__icontains=word)
                | Q(category__parent__name__icontains=word)
                | Q(account__in=named)
            )
            if WHOLE_NUMBER.fullmatch(word) and not transactions.filter(in_a_name).exists():
                amount = _money(word)
                self.parts.append(Part(_shown(amount), word))
                in_a_name = _exactly(amount)
            else:
                words.append(word)
            query &= in_a_name
        self.query, self.words = query, words
        return transactions.filter(query)


def _money(text):
    try:
        return Decimal(text.replace(",", ""))
    except InvalidOperation:  # pragma: no cover - the pattern only matches numbers
        return None


def _shown(amount):
    text = f"{amount:,.2f}"
    return f"${text.removesuffix('.00')}"


def _size(lookup, amount):
    """An amount's size, whichever way the money went."""
    if lookup in ("gt", "gte"):
        return Q(**{f"amount__{lookup}": amount}) | Q(
            **{f"amount__{'lt' if lookup == 'gt' else 'lte'}": -amount}
        )
    other = "gt" if lookup == "lt" else "gte"
    return Q(**{f"amount__{lookup}": amount, f"amount__{other}": -amount})


def _exactly(amount):
    return Q(amount=amount) | Q(amount=-amount)


def _amount(name, match):
    found = [_money(group) for group in match.groups() if group]
    if name == "between":
        low, high = sorted(found)
        return f"{_shown(low)} to {_shown(high)}", _size("gte", low) & _size("lte", high)
    amount = found[0]
    if name == "exactly":
        return _shown(amount), _exactly(amount)
    return f"{name} {_shown(amount)}", _size(LOOKUPS[name], amount)


def _month(year, month):
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def _months_back(day, count):
    index = day.year * 12 + day.month - 1 - count
    return date(index // 12, index % 12 + 1, 1)


def _span(text, today):
    """(first day, last day) `text` names, or None when it isn't a real date."""
    text = " ".join(text.lower().replace(",", " ").replace(".", " ").split())
    text = re.sub(r"(?<=\d)(?:st|nd|rd|th)\b", "", text)
    if text == "today":
        return today, today
    if text == "yesterday":
        return today - timedelta(days=1), today - timedelta(days=1)
    which, _, unit = text.partition(" ")
    if which in ("this", "last") and unit in ("week", "month", "year"):
        back = which == "last"
        if unit == "week":
            monday = today - timedelta(days=today.weekday() + 7 * back)
            return monday, monday + timedelta(days=6)
        if unit == "month":
            first = _months_back(today, int(back))
            return _month(first.year, first.month)
        return date(today.year - back, 1, 1), date(today.year - back, 12, 31)
    if rolling := re.fullmatch(r"last (\d+) (days|weeks|months)", text):
        count, unit = int(rolling[1]), rolling[2]
        if not count:
            return None
        if unit == "months":
            return _months_back(today, count - 1), today
        days = count * (7 if unit == "weeks" else 1)
        return today - timedelta(days=days - 1), today
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            day = date.fromisoformat(text)
            return day, day
        if re.fullmatch(r"\d{4}-\d{2}", text):
            return _month(int(text[:4]), int(text[5:]))
        if re.fullmatch(r"\d{4}", text):
            return date(int(text), 1, 1), date(int(text), 12, 31)
        name, *numbers = text.split()
        month, numbers = MONTHS[name], [int(n) for n in numbers]
        year = numbers.pop() if numbers and numbers[-1] > 31 else None
        day = numbers[0] if numbers else None
        if day:
            found = date(year or today.year, month, day)
            if year is None and found > today:
                found = date(today.year - 1, month, day)
            return found, found
        if year is None:
            year = today.year - (month > today.month)
        return _month(year, month)
    except (ValueError, KeyError):
        return None


def _days(match, today):
    """(label, Q) for a day, a span or a "since"/"before" one."""
    joining, text = (match[1] or "").lower(), match[2]
    span = _span(text, today)
    if span is None:
        return None
    start, end = span
    try:
        start = end + timedelta(days=1) if joining == "after" else start
        end = start - timedelta(days=1) if joining == "before" else end
    except OverflowError:
        return None  # nothing is after the last day there is
    if joining in ("since", "after"):
        return f"since {dates.full(start)}", Q(date__gte=start)
    if joining in ("before", "until"):
        return f"up to {dates.full(end)}", Q(date__lte=end)
    return _from_to(start, end)


def _days_between(match, today):
    """(label, Q) for "Nov 1 to Nov 30". An end with no year is the first one after the start,
    so on Dec 23 "Dec 1 to Dec 31" is all of this December."""
    first, last = (text for text in match.groups() if text)
    start = _span(first, today)
    if start is None:
        return None
    try:
        year_on = start[0] + timedelta(days=364)
    except OverflowError:
        return None
    end = _span(last, year_on if re.match(MONTH, last, re.IGNORECASE) else today)
    if end is None:
        return None
    start, end = sorted([start, end])
    return _from_to(start[0], end[1])


def _from_to(start, end):
    if start == end:
        label = dates.full(start)
    elif (start, end) == _month(start.year, start.month):
        label = f"{start:%B %Y}"
    elif (start, end) == (date(start.year, 1, 1), date(start.year, 12, 31)):
        label = str(start.year)
    else:
        label = f"{dates.full(start)} to {dates.full(end)}"
    return label, Q(date__gte=start, date__lte=end)


def _kind(match):
    # Ignoring case also ignores the dot of "ı", which `lower` keeps.
    kind = KINDS.get(match[1].lower())
    return (match[1].capitalize(), Q(kind=kind)) if kind else None


def parse(text, today):
    """What `text` asks for, as a Search. Nothing typed matches everything."""
    text = " ".join((text or "").split())
    search = Search(text)
    left = text

    def take(rule, read):
        """Reads every match of `rule` out of what's left; one it can't use stays as words."""
        nonlocal left
        kept, at = [], 0
        for match in rule.finditer(left):
            found = read(match)
            if found is None:
                continue
            label, query = found
            search.parts.append(Part(label, match[0].strip()))
            search.query &= query
            kept.append(left[at : match.start()])
            at = match.end()
        left = " ".join([*kept, left[at:]])

    take(QUOTED_RULE, lambda m: (f"“{m[1]}”", Q(merchant_key__contains=merchant_key(m[1]))))
    # Days before amounts: "2026-12-03" and "Dec 3" hold numbers of their own.
    take(DAYS_RULE, lambda m: _days_between(m, today))
    take(DAY_RULE, lambda m: _days(m, today))
    for name, rule in AMOUNT_RULES:
        take(rule, lambda m, name=name: _amount(name, m))
    take(KIND_RULE, _kind)
    take(UNCATEGORIZED_RULE, lambda m: ("Uncategorized", Q(category=None)))
    for word in left.split():
        word = word.strip(",.;:!?()")
        if word and word.lower() not in JOINING:
            search.words.append(word)
    return search


def exactly(merchant):
    """The search text that finds one merchant by name, whatever words are in it."""
    return '"' + merchant.replace('"', " ") + '"'
