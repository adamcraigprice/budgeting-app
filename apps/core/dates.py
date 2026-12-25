"""Dates in the app's words, the way the templates' `date` filter writes them
(`config/formats/en_CA/formats.py`)."""


def month_day(day):
    """ "Dec 24", for a date whose year is plain."""
    return f"{day:%b} {day.day}"


def full(day):
    """ "Dec 24, 2026"."""
    return f"{month_day(day)}, {day.year}"


def span(first, last):
    """ "Dec 1 to Dec 22, 2026", "Jan 1, 2024 to Nov 30, 2025", for the middle of a sentence."""
    if first == last:
        return full(first)
    return f"{full(first) if first.year != last.year else month_day(first)} to {full(last)}"


def between(start, end):
    """ "Dec 14 – 20, 2026", "Dec 28, 2026 – Jan 3, 2027"."""
    if start.year != end.year:
        return f"{full(start)} – {full(end)}"
    last = f"{end.day}, {end.year}" if start.month == end.month else full(end)
    return f"{month_day(start)} – {last}"
