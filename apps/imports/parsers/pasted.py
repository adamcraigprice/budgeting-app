"""Transactions copied from a bank's web page as plain text, with no tabs or commas between their
cells: each cell on a line of its own, or a line per transaction with only spaces in it. They're
put back into columns here, then read like any file with no header row (parsers.mapped)."""

import re

from .base import parse_amount
from .mapped import CENTS, HEADER_SEARCH_LINES, is_date

# "- $ 22.40" is one amount.
SPACED_AMOUNT = re.compile(r"(?:(?<= )|^)([-−]?) ?\$ ?(?=\d)")


def rows(text):
    """The transactions in `text` as lists of cells (dates, then text, then amounts), or None
    when it isn't either of those: the text is then read as a CSV."""
    if "\t" in text:
        return None
    lines = [" ".join(line.split()) for line in text.splitlines() if line.strip()]
    lines = [SPACED_AMOUNT.sub(r"\1$", line) for line in lines]
    found = _a_cell_a_line(lines) or _a_row_a_line(lines)
    # Every row needs the same columns, or a balance could be read as an amount.
    if not found or len({(len(dates), len(money)) for dates, _, money in found}) > 1:
        return None
    if len({len(words) for _, words, _ in found}) > 1:
        found = [(dates, [" ".join(words)], money) for dates, words, money in found]
    return [[*dates, *words, *money] for dates, words, money in found]


def _is_money(text):
    """An amount as a page prints it, not a reference or store number."""
    return parse_amount(text) is not None and ("$" in text or bool(CENTS.search(text)))


def _a_cell_a_line(lines):
    """Date, text and amount lines that take turns. A date followed by several transactions
    counts for all of them."""
    found, dates, words, money = [], [], [], []
    for number, line in enumerate(lines):
        if is_date(line):
            if words and not money:
                return None
            if money:
                found.append((dates, words, money))
                dates, words, money = [], [], []
            dates = [*dates, line]
        elif not dates:
            if number >= HEADER_SEARCH_LINES:
                return None  # the page's own headings may come first, but not a whole file
        elif _is_money(line):
            if not words:
                return None
            money = [*money, line]
        else:
            if money:
                found.append((dates, words, money))
                words, money = [], []
            words = [*words, line]
    return [*found, (dates, words, money)] if money else found


def _a_row_a_line(lines):
    """Lines that start with a date and end with an amount. Headings may come before them and
    totals after, but nothing between: a line that can't be read there would go missing."""
    read = [_row(line) for line in lines]
    kept = [number for number, row in enumerate(read) if row]
    if not kept or kept[0] >= HEADER_SEARCH_LINES or len(kept) != kept[-1] - kept[0] + 1:
        return None
    return [read[number] for number in kept]


def _row(line):
    words, money = line.split(" "), []
    # "2026-12-23" is one word, "Dec 23, 2026" three.
    length = next((n for n in (1, 3) if is_date(" ".join(words[:n]))), 0)
    if not length:
        return None
    day, words = " ".join(words[:length]), words[length:]
    while words and _is_money(words[-1]):
        money.insert(0, words.pop())
    text = " ".join(words)
    return ([day], [text], money) if text and money else None
