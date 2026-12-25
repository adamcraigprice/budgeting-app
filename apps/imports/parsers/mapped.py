"""Layouts the user maps themselves, for CSV files no built-in layout recognises.

A file with a header row is matched later by a blind index of that header. A file with no header
row (the user names its columns) is matched, like CIBC's, by its first line's shape: the same
number of columns, and a date and amount where the mapping expects them.
"""

import re
from dataclasses import dataclass, field
from datetime import date

from django.core.exceptions import ValidationError

from apps.core.crypto import blind_index

from .base import ParsedRow, normalise_header, parse_amount, parse_date, running_balance
from .details import adds_up, last4

NAME = "column_mapping"
# The same answer for a file and for pasted text (static/js/imports.js).
NO_TRANSACTIONS = (
    "We don't recognise any transactions in this. Each one needs a date with its year, a "
    "description and an amount. Download the statement from your bank as Quicken (QFX), CSV or "
    "PDF, or copy the whole table from its page and paste it."
)

# Offered on the mapping form, in this order (the first that fits a column's samples is guessed).
DATE_FORMATS = [
    ("%Y-%m-%d", "2026-09-30"),
    ("%Y/%m/%d", "2026/09/30"),
    ("%Y%m%d", "20260930"),
    ("%m/%d/%Y", "09/30/2026 (month first)"),
    ("%d/%m/%Y", "30/09/2026 (day first)"),
    ("%m/%d/%y", "09/30/26 (month first)"),
    ("%d/%m/%y", "30/09/26 (day first)"),
    ("%d-%b-%Y", "30-Sep-2026"),
    ("%d %b %Y", "30 Sep 2026"),
    ("%b %d, %Y", "Sep 30, 2026"),
    ("%B %d, %Y", "September 30, 2026"),
    ("%m-%d-%Y", "09-30-2026 (month first)"),
    ("%d-%m-%Y", "30-09-2026 (day first)"),
]
# Rows shown on the mapping form, and rows read to guess it.
SAMPLE_ROWS = 3
GUESS_ROWS = 200
# A column of amounts needs this many lines before their signs say anything.
MOSTLY_FROM = 3
# A header row has to appear within this many lines, like the built-in layouts' headers.
HEADER_SEARCH_LINES = 20

DESCRIPTION_WORDS = ("description", "memo", "payee", "merchant", "details", "name")
DEBIT_WORDS = ("debit", "withdrawal", "money out", "paid out")
CREDIT_WORDS = ("credit", "deposit", "money in", "paid in")
BALANCE_WORDS = ("balance",)
# Header names of the column holding the account's or card's own number.
NUMBER_HEADER = re.compile(r"\b(?:account|acct|card)\s*(?:number|no\.?|num\.?|#)", re.IGNORECASE)
CENTS = re.compile(r"[.,]\d{2}\)?\s*\$?$")


def header_hash(cells):
    """The blind index a header row is matched by: its normalised cells, trailing blanks
    dropped, so the hash never depends on spacing, quoting or case."""
    cells = [normalise_header(cell) for cell in cells]
    while cells and not cells[-1]:
        cells.pop()
    return blind_index("\x1f".join(cells), "import_header")


def trimmed(cells, minimum=0):
    """The cells without trailing blank ones, but never fewer than `minimum`."""
    cells = list(cells)
    while len(cells) > minimum and not cells[-1].strip():
        cells.pop()
    return cells


def is_date(text):
    return any(parse_date(text.strip(), fmt) for fmt, _ in DATE_FORMATS)


def looks_like_data(cells):
    """True when a line holds a date or an amount, so it's a transaction, not a header."""
    return any(cell.strip() and (is_date(cell) or parse_amount(cell) is not None) for cell in cells)


@dataclass(frozen=True)
class MappedLayout:
    """A layout built from a ColumnMapping, read like the built-in ones (see parsers.parse)."""

    has_header: bool
    header_hash: str  # empty for files with no header row
    column_count: int
    date_column: int
    description_column: int
    amount_style: str  # an AmountStyle value
    date_format: str
    amount_column: int | None = None
    debit_column: int | None = None
    credit_column: int | None = None
    currency_column: int | None = None
    balance_column: int | None = None
    number_column: int | None = None  # only its last 4 digits are ever kept
    mapping_id: object = None
    name = NAME
    bank = ""
    account_type = ""

    @classmethod
    def from_mapping(cls, mapping, header_hash=""):
        return cls(
            has_header=mapping.has_header,
            header_hash=mapping.header_hash or header_hash,
            column_count=mapping.column_count,
            date_column=mapping.date_column,
            description_column=mapping.description_column,
            amount_style=mapping.amount_style,
            date_format=mapping.date_format,
            amount_column=mapping.amount_column,
            debit_column=mapping.debit_column,
            credit_column=mapping.credit_column,
            currency_column=mapping.currency_column,
            balance_column=mapping.balance_column,
            number_column=number_column(mapping.names) if mapping.has_header else None,
            mapping_id=mapping.pk,
        )

    def matches(self, cells):
        if self.has_header:
            return header_hash(cells) == self.header_hash
        return len(trimmed(cells, self.column_count)) == self.column_count and (
            self.parse_row(cells) is not None
        )

    def fits(self, preview):
        """True when the mapping could read a Preview's rows."""
        if self.has_header:
            return self.header_hash == preview.header_hash
        return bool(preview.rows) and self.matches(preview.rows[0])

    def step(self, cells):
        """The line's RunningBalance, or None (see CSVLayout.step)."""
        row = self.parse_row(cells)
        if row is None or self.balance_column is None or self.balance_column >= len(cells):
            return None
        return running_balance(
            row.date.isoformat(), "%Y-%m-%d", str(row.amount), cells[self.balance_column]
        )

    def last4(self, cells):
        index = self.number_column
        return last4(cells[index]) if index is not None and index < len(cells) else ""

    def parse_row(self, cells):
        def cell(index):
            return cells[index].strip() if index < len(cells) else None

        day_text, description = cell(self.date_column), cell(self.description_column)
        if day_text is None or description is None:
            return None
        day = parse_date(day_text, self.date_format)
        if day is None:
            return None
        if self.amount_style == "debit_credit":
            amount = self.debit_credit(cell(self.debit_column), cell(self.credit_column))
        else:
            text = cell(self.amount_column)
            amount = parse_amount(text) if text else None
            if amount is not None and self.amount_style == "positive_out":
                amount = -amount
        if amount is None:
            return None
        currency = ""
        if self.currency_column is not None:
            currency = (cell(self.currency_column) or "").upper()
        return ParsedRow(date=day, amount=amount, description=description, currency=currency)

    @staticmethod
    def debit_credit(debit, credit):
        """Money in minus money out. A blank column counts as zero, but not both; some banks
        write money out as negative in its own column, so signs are ignored."""
        if not debit and not credit:
            return None
        amounts = [parse_amount(text) if text else 0 for text in (debit, credit)]
        if None in amounts:
            return None
        return abs(amounts[1]) - abs(amounts[0])


@dataclass
class Preview:
    """What the mapping form shows about an unknown file: its column names (or none, for a file
    with no header row) and a few values from each column, identifiers already stripped."""

    has_header: bool
    names: list[str]
    samples: list[list[str]]  # per column
    header_hash: str = ""
    # The file's first rows as they are, read to guess the mapping and never shown or kept.
    rows: list[list[str]] = field(default_factory=list, repr=False)
    # The AmountStyle value of a single amount column, when the page says it (pasted.Rows).
    style: str = ""

    @property
    def column_count(self):
        return len(self.names)

    def columns(self):
        """(index, name, samples) per column."""
        return list(zip(range(self.column_count), self.names, self.samples, strict=True))

    def guess(self):
        """Initial mapping form values: the first column of dates in the format that fits every
        row, the description by its name or its text, and the amounts by their names, or by
        what the numbers do (see _amounts)."""
        guess = {}
        names = [" ".join(name.split()).casefold() for name in self.names]
        columns = range(self.column_count)
        values = [
            [text for cells in self.rows if index < len(cells) and (text := cells[index].strip())]
            for index in columns
        ]
        dated = [(index, fmt) for index in columns if (fmt := date_format_for(values[index]))]
        if dated:
            guess["date_column"], guess["date_format"] = dated[0]
        dates = {index for index, _ in dated}
        numeric = [
            index
            for index in columns
            if index not in dates
            and values[index]
            and all(parse_amount(value) is not None for value in values[index])
        ]
        # Amounts have cents; a column of whole numbers is a cheque or item number.
        money = [i for i in numeric if any(CENTS.search(value) for value in values[i])] or numeric
        text = [i for i in columns if i not in dates and i not in numeric and values[i]]

        def named(words, among=columns):
            if not self.has_header:
                return None
            return next(
                (i for i in among if any(word in names[i] for word in words)),
                None,
            )

        description = named(DESCRIPTION_WORDS, [i for i in columns if i not in dates])
        if description is None and text:
            # The fullest text column that isn't the same word on every line.
            description = max(text, key=lambda i: (len(set(values[i])) > 1, -i))
        if description is not None:
            guess["description_column"] = description
        balance = named(BALANCE_WORDS)
        currency = named(("currency",))
        if currency is not None:
            guess["currency_column"] = currency
        money = [i for i in money if i != description]
        guess.update(self._amounts(guess, named, money, balance, values))
        return guess

    def _amounts(self, guess, named, money, balance, values):
        """The amount columns: named ones, else whichever reading of the numbers the file's own
        running balance proves, else two columns that take turns (money out, then in), else the
        first one. A single column that's mostly positive counts money out as positive, since
        most lines on any statement are spending."""
        amount = named(("amount",), [i for i in money if i != balance])
        debit, credit = named(DEBIT_WORDS, money), named(CREDIT_WORDS, money)
        if amount is None and debit is not None and credit is not None and debit != credit:
            found = {"amount_style": "debit_credit", "debit_column": debit, "credit_column": credit}
            return found if balance is None else {**found, "balance_column": balance}

        def single(index):
            if self.style:
                return [{"amount_column": index, "amount_style": self.style}]
            amounts = [parse_amount(value) for value in values[index]]
            positive = sum(1 for value in amounts if value > 0)
            styles = ["negative_out", "positive_out"]
            if len(amounts) >= MOSTLY_FROM and positive > len(amounts) / 2:
                styles.reverse()
            return [{"amount_column": index, "amount_style": style} for style in styles]

        def pair(first, second):
            return [
                {"amount_style": "debit_credit", "debit_column": out, "credit_column": into}
                for out, into in ((first, second), (second, first))
            ]

        if amount is not None:
            candidates = single(amount)
        else:
            movers = [i for i in money if i != balance]
            taking_turns = [
                (a, b) for a in movers for b in movers if a < b and self._take_turns(a, b)
            ]
            candidates = [each for a, b in taking_turns for each in pair(a, b)]
            candidates += [each for i in movers for each in single(i)]
        if "date_column" in guess and "description_column" in guess:
            for found in candidates:
                used = {found.get(k) for k in ("amount_column", "debit_column", "credit_column")}
                for index in [balance] if balance is not None else money:
                    if index not in used and self.proves(
                        {**guess, **found, "balance_column": index}
                    ):
                        return {**found, "balance_column": index}
        found = candidates[0] if candidates else {}
        return found if balance is None or not found else {**found, "balance_column": balance}

    def _take_turns(self, first, second):
        """True when every line fills exactly one of the two columns, and both get used."""
        filled = [
            (bool(cells[first].strip()), bool(cells[second].strip()))
            for cells in self.rows
            if max(first, second) < len(cells)
        ]
        return bool(filled) and all(a != b for a, b in filled) and len(set(filled)) == 2

    def proves(self, values):
        """True when the file's running balance follows from the amounts, read with these
        mapping form values (see details.adds_up: right amounts, whichever way they go)."""
        if values.get("balance_column") is None:
            return False
        layout = MappedLayout(
            has_header=self.has_header,
            header_hash=self.header_hash,
            column_count=self.column_count,
            **{k: v for k, v in values.items() if k in MappedLayout.__dataclass_fields__},
        )
        steps = [step for cells in self.rows if (step := layout.step(cells))]
        return len(steps) == len(self.rows) and adds_up(steps)


def date_format_for(values):
    """The DATE_FORMATS entry every value fits, or None. When day-first and month-first both
    fit, the one that keeps the statement shortest and out of the future is the right one."""
    if not values:
        return None
    today, fitting = date.today(), []
    for position, (fmt, _) in enumerate(DATE_FORMATS):
        days = [parse_date(value, fmt) for value in values]
        if None not in days:
            fitting.append((max(days) > today, max(days) - min(days), position, fmt))
    return min(fitting)[3] if fitting else None


def display(value):
    """A cell as the mapping screen shows it: identifiers stripped, dates and amounts whole."""
    from ..cleaning import strip_identifiers

    if is_date(value) or (CENTS.search(value) and parse_amount(value) is not None):
        return value
    return strip_identifiers(value)


def preview(lines):
    """A Preview of CSV `lines` (lists of cells), or a ValidationError when no line has a date,
    since then no answer to "which column is which?" could read it."""
    from ..cleaning import strip_identifiers

    header, data, first = None, [], True
    for line_number, cells in enumerate(lines):
        if not any(cell.strip() for cell in cells):
            continue
        if header is None and not data:
            if looks_like_data(cells):
                # Rows with no header are matched later by the first line only, so a title line
                # before them leaves nothing to map.
                if not first:
                    break
                data.append(cells)
            elif line_number >= HEADER_SEARCH_LINES:
                break
            elif sum(1 for cell in cells if cell.strip()) >= 2:
                header = trimmed(cells)
            first = False
            continue
        data.append(cells)
        if len(data) >= GUESS_ROWS:
            break
    if not any(is_date(cell) for cells in data for cell in cells):
        raise ValidationError(NO_TRANSACTIONS)
    if header is None:
        count = max(len(trimmed(cells)) for cells in data[:SAMPLE_ROWS])
        names = [f"Column {index + 1}" for index in range(count)]
    else:
        count = len(header)
        names = [
            strip_identifiers(cell.strip()) or f"Column {index + 1}"
            for index, cell in enumerate(header)
        ]
    samples = [[] for _ in range(count)]
    for cells in data[:SAMPLE_ROWS]:
        for index in range(count):
            value = display(cells[index].strip()) if index < len(cells) else ""
            if value:
                samples[index].append(value)
    return Preview(
        has_header=header is not None,
        names=names,
        samples=samples,
        header_hash=header_hash(header) if header is not None else "",
        # A totals line at the end has no date and would spoil every column's guess.
        rows=[cells for cells in data if any(is_date(cell) for cell in cells)] or data,
        style=getattr(lines, "style", ""),
    )


def number_column(names):
    """The column of a header naming the account's or card's own number, or None."""
    return next((i for i, name in enumerate(names) if NUMBER_HEADER.search(name)), None)
