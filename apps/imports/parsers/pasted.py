"""Transactions copied from a bank's web page. As plain text they have no tabs or commas between
their cells: each cell is on a line of its own, or there's a line per transaction with only
spaces in it. They're put back into columns here, then read like any file with no header row
(parsers.mapped). A copied table with tabs has its columns already (`table`).

A page has more on it than its table. Titles, a total or a page number go by quietly, but a line
that starts with a date is a transaction until the user says otherwise: when it can't be read,
the whole paste is refused with that line named, so it's never lost without a word."""

import re
from collections import Counter

from django.core.exceptions import ValidationError

from .base import parse_amount
from .mapped import CENTS, HEADER_SEARCH_LINES, is_date

# "- $ 22.40" is one amount.
SPACED_AMOUNT = re.compile(r"(?:(?<= )|^)([-−]?) ?\$ ?(?=\d)")
# "$500.00 CR" is a credit, money in, and "$500.00 DR" (or DB) a debit. The mark is part of its
# amount, next to it or on the next line.
SPACED_MARK = re.compile(r"(\$\d[\d,]*(?:\.\d\d)?|\d[.,]\d\d)(\)?) \(?(CR|DR|DB)\)?(?= |$)", re.I)
MARKED = re.compile(r"^(?P<amount>.*\d\)?)(?P<mark>CR|DR|DB)$", re.I)
MARK = re.compile(r"^\(?(?:CR|DR|DB)\)?$", re.I)
# What a page prints under its last row, on a line of its own with the amount on the next one.
SUMMARY = re.compile(
    r"^(?:(?:sub-?\s?|grand )?totals?(?: (?:amount|debits?|credits?|withdrawals?|deposits?"
    r"|purchases|payments|spent))?|(?:(?:opening|closing|new|previous|current|starting|ending"
    r"|available|statement|account) )?balance):?$",
    re.I,
)
UNREAD_LINE_LENGTH = 80


class Rows(list):
    """Lists of cells, and the AmountStyle value their amounts are in when the page itself says
    which ones are money in (`style`), so nothing has to be guessed from their signs."""

    style = ""


class UnreadLine(ValidationError):
    def __init__(self, line):
        from ..cleaning import strip_identifiers

        line = strip_identifiers(line)
        if len(line) > UNREAD_LINE_LENGTH:
            line = f"{line[:UNREAD_LINE_LENGTH].rstrip()}…"
        super().__init__(
            f'We can\'t read this line: "{line}". Each transaction needs its date with the year, '
            "what it was, and an amount like $12.34. Fix the line or take it out, then try again."
        )


def rows(text):
    """The transactions in `text` as Rows (dates, then text, then amounts), or None when it isn't
    either of those: the text is then read as a CSV. Raises UnreadLine when it is one of them
    and a line that starts with a date can't be read."""
    if "\t" in text:
        return None
    lines = []
    for line in text.splitlines():
        line = _tidy(line)
        if MARK.match(line) and lines and _is_money(lines[-1]):
            lines[-1] += line.strip("()")
        elif line:
            lines.append(line)
    found = _a_cell_a_line(lines) or _a_row_a_line(lines)
    # Every row needs the same columns, or a balance could be read as an amount.
    if not found or len({(len(dates), len(money)) for dates, _, money in found}) > 1:
        return None
    if any(MARKED.match(cell) for _, _, money in found for cell in money[1:]):
        # A balance's mark means something else for an account than for a card, so it's left out.
        found = [(dates, words, money[:1]) for dates, words, money in found]
    if len({len(words) for _, words, _ in found}) > 1:
        found = [(dates, [" ".join(words)], money) for dates, words, money in found]
    dates, words, _ = found[0]
    return _credits([[*dates, *words, *money] for dates, words, money in found], len(dates + words))


def table(lines):
    """Rows of pasted text that has its cells already, copied with its tabs. The page's own
    header, titles and totals stay in it."""
    read = Rows(
        [_tidy(cell) if _is_money(_tidy(cell)) else cell for cell in line] for line in lines
    )
    dated = {number: _money_columns(cells) for number, cells in enumerate(read) if _is_dated(cells)}
    first = {columns[0] for columns in dated.values() if columns}
    if not first:
        return read
    column = min(first)
    beside = {each for columns in dated.values() if columns[:1] == [column] for each in columns}
    if not first <= beside:
        return read  # money out and in have a column each
    # A row with only its balance (an opening balance) isn't a transaction.
    dated = [number for number, columns in dated.items() if columns[:1] in ([], [column])]
    for number in dated:
        if column >= len(read[number]) or _amount(read[number][column]) is None:
            raise UnreadLine(" ".join(cell.strip() for cell in read[number] if cell.strip()))
    signed = _credits([read[number] for number in dated], column)
    for number, cells in zip(dated, signed, strict=True):
        read[number] = cells
    read.style = signed.style
    return read


def _is_dated(cells):
    return any(is_date(cell) for cell in cells)


def _money_columns(cells):
    return [i for i, cell in enumerate(cells) if not is_date(cell) and _is_money(cell)]


def _credits(found, column):
    """Rows with the page's own CR and DR marks in `column` read: a credit is written as a minus
    there and a debit as a plain amount, the way a card's page counts purchases as positive. An
    amount with no mark is the other one of the two."""
    cells = [MARKED.match(row[column]) for row in found]
    marks = {"in" if cell["mark"].upper() == "CR" else "out" for cell in cells if cell}
    if not marks:
        return Rows(found)
    plain = [parse_amount(row[column]) for row, cell in zip(found, cells, strict=True) if not cell]
    # With both signs among them already, the minus is the page's own way of saying money in.
    unmarked = "" if len(marks) > 1 or len({amount < 0 for amount in plain}) > 1 else marks.pop()
    read = Rows()
    for row, cell in zip(found, cells, strict=True):
        if cell:
            credit = cell["mark"].upper() == "CR"
        elif unmarked:
            credit = unmarked == "out"
        else:
            credit = parse_amount(row[column]) < 0
        amount = abs(parse_amount(cell["amount"] if cell else row[column]))
        read.append([*row[:column], f"{-amount if credit else amount}", *row[column + 1 :]])
    read.style = "positive_out"
    return read


def _tidy(text):
    """The text with each amount's own spaces closed up."""
    return SPACED_MARK.sub(r"\1\2\3", SPACED_AMOUNT.sub(r"\1$", " ".join(text.split())))


def _amount(text):
    """The amount without its CR or DR mark, or None."""
    marked = MARKED.match(text)
    return parse_amount(marked["amount"] if marked else text)


def _is_money(text):
    """An amount as a page prints it, not a reference or store number."""
    if marked := MARKED.match(text):
        text = marked["amount"]
    return parse_amount(text) is not None and ("$" in text or bool(CENTS.search(text)))


def _date_words(line):
    """How many of the line's first words are its date: "2026-12-23" is one, "Dec 23, 2026"
    three, and 0 when it doesn't start with one."""
    words = line.split(" ")
    return next((count for count in (1, 3) if is_date(" ".join(words[:count]))), 0)


def _a_cell_a_line(lines):
    """Date, text and amount lines that take turns. A date followed by several transactions
    counts for all of them."""
    found, dates, words, money, unread = [], [], [], [], []
    own_date = False  # whether `dates` were printed for this transaction, or carry over
    for number, line in enumerate(lines):
        if is_date(line):
            if money:
                found.append((dates, words, money))
            elif words:
                unread.append(" ".join([*dates, *words]))
            if money or words:
                dates, words, money = [], [], []
            dates, own_date = [*dates, line], True
        elif not dates:
            # The page's own headings may come first, but not a whole file.
            if not found and number >= HEADER_SEARCH_LINES:
                return None
            if _date_words(line):
                unread.append(line)
        elif _is_money(line):
            if not words:
                return None
            money = [*money, line]
        else:
            if money:
                found.append((dates, words, money))
                words, money, own_date = [], [], False
                if SUMMARY.match(line):
                    dates = []
                    continue
            if not own_date and _date_words(line):
                unread.append(line)
                continue
            words = [*words, line]
    if money:
        found.append((dates, words, money))
    elif own_date:
        unread.append(" ".join([*dates, *words]))
    if found and unread:
        raise UnreadLine(unread[0])
    return found


def _a_row_a_line(lines):
    """Lines that start with a date and end with an amount. Headings may come before them and
    totals after, but nothing between: a line that can't be read there would go missing."""
    read = [_row(line) for line in lines]
    kept = [number for number, row in enumerate(read) if row]
    if not kept or kept[0] >= HEADER_SEARCH_LINES:
        return None
    for line, row in zip(lines, read, strict=True):
        if row is None and _date_words(line):
            raise UnreadLine(line)
    if len(kept) != kept[-1] - kept[0] + 1:
        return None
    # The one line with fewer or more amounts than the rest: an opening balance, say.
    counts = Counter(len(read[number][2]) for number in kept)
    if len(kept) > 2 and len(counts) == 2 and min(counts.values()) == 1:
        rare = min(counts, key=counts.get)
        raise UnreadLine(next(lines[number] for number in kept if len(read[number][2]) == rare))
    return [read[number] for number in kept]


def _row(line):
    count = _date_words(line)
    if not count:
        return None
    words, money = line.split(" "), []
    day, words = " ".join(words[:count]), words[count:]
    while words and _is_money(words[-1]):
        money.insert(0, words.pop())
    text = " ".join(words)
    return ([day], [text], money) if text and money else None
