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

from .base import parse_amount, parse_date
from .mapped import CENTS, HEADER_SEARCH_LINES, MOSTLY_FROM, date_format_for, is_date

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
    if len({len(words) for _, words, _ in found}) > 1:
        found = [(dates, [" ".join(words)], money) for dates, words, money in found]
    dates, words, _ = found[0]
    return _signed([[*dates, *words, *money] for dates, words, money in found], len(dates + words))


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
    for number, columns in dated.items():
        # A row with only its balance (an opening balance) isn't a transaction.
        opening = columns and columns[0] != column
        if not opening and _amount("".join(read[number][column : column + 1])) is None:
            raise UnreadLine(" ".join(cell.strip() for cell in read[number] if cell.strip()))
    signed = _signed([read[number] for number in dated], column)
    for number, cells in zip(dated, signed, strict=True):
        read[number] = cells
    read.style = signed.style
    return read


def _is_dated(cells):
    return any(is_date(cell) for cell in cells)


def _money_columns(cells):
    return [i for i, cell in enumerate(cells) if not is_date(cell) and _is_money(cell)]


def _signed(found, column):
    """Rows with the amounts in `column` signed the way the page itself says: by its CR and DR
    marks, else by its running balance. With neither they stay as they are."""
    # A balance's mark means something else for an account than for a card, so it's left out.
    found = [
        ["" if i != column and MARKED.match(cell) else cell for i, cell in enumerate(row)]
        for row in found
    ]
    cells = [MARKED.match(row[column]) if column < len(row) else None for row in found]
    return _by_marks(found, column, cells) if any(cells) else _by_balance(found, column)


def _by_balance(found, column):
    """Rows whose running balance says which amounts came in: each amount is what the balance
    changed by from the row before it, up or down, so an amount with no sign of its own gets a
    minus when the balance fell. The oldest row has nothing before it: its amount is taken as
    money out, like most lines are, unless nearly everything here came in."""
    amounts = [parse_amount("".join(row[column : column + 1])) for row in found]
    for index in range(min(len(row) for row in found)):
        if index == column or not all(_is_money(row[index]) for row in found):
            continue
        changes = _changes(found, amounts, [parse_amount(row[index]) for row in found])
        if changes is None:
            continue
        known = [(a, c) for a, c in zip(amounts, changes, strict=True) if None not in (a, c)]
        read = Rows(found)
        if any(amount < 0 for amount in amounts if amount):
            # The page has signs of its own, and the balance says which one is money in.
            if all(amount == change for amount, change in known):
                read.style = "negative_out"
            elif all(amount == -change for amount, change in known):
                read.style = "positive_out"
            return read
        rises = sum(change > 0 for _, change in known)
        rest = 1 if rises >= MOSTLY_FROM and rises > len(known) / 2 else -1
        for row, (cells, amount, change) in enumerate(zip(found, amounts, changes, strict=True)):
            if amount and (rest if change is None else change) < 0:
                minus = "-" + "".join(cells[column].split())
                read[row] = [*cells[:column], minus, *cells[column + 1 :]]
        read.style = "negative_out"
        return read
    return Rows(found)


def _changes(found, amounts, balances):
    """What each row's balance changed by (None for the oldest one), or None when they aren't the
    amounts. The dates say whether the oldest row is first or last, else the arithmetic does."""
    dates = [next(cell.strip() for cell in row if is_date(cell)) for row in found]
    fmt = date_format_for(dates)
    first, last = (parse_date(dates[0], fmt), parse_date(dates[-1], fmt)) if fmt else (None, None)
    ways = []
    if first is None or first <= last:
        ways.append([None, *balances[:-1]])
    if first is None or first >= last:
        ways.append([*balances[1:], None])
    fits = []
    for before in ways:
        changes = [
            None if was is None else now - was for now, was in zip(balances, before, strict=True)
        ]
        known = [(a, c) for a, c in zip(amounts, changes, strict=True) if None not in (a, c)]
        if known and all(abs(amount) == abs(change) for amount, change in known):
            fits.append(changes)
    return fits[0] if len(fits) == 1 else None


def _by_marks(found, column, cells):
    """Rows with the page's own CR and DR marks in `column` read: a credit is written as a minus
    there and a debit as a plain amount, the way a card's page counts purchases as positive. An
    amount with no mark is the other one of the two."""
    marks = {"in" if cell["mark"].upper() == "CR" else "out" for cell in cells if cell}
    amounts = [parse_amount("".join(row[column : column + 1])) for row in found]
    plain = [amount for amount in amounts if amount is not None]
    # With both signs among them already, the minus is the page's own way of saying money in.
    unmarked = "" if len(marks) > 1 or len({amount < 0 for amount in plain}) > 1 else marks.pop()
    read = Rows()
    for row, cell, amount in zip(found, cells, amounts, strict=True):
        if cell:
            credit, amount = cell["mark"].upper() == "CR", parse_amount(cell["amount"])
        elif amount is None:
            read.append(row)
            continue
        else:
            credit = unmarked == "out" if unmarked else amount < 0
        amount = -abs(amount) if credit else abs(amount)
        read.append([*row[:column], str(amount), *row[column + 1 :]])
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
