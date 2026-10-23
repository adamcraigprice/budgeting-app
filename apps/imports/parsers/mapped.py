"""Layouts the user maps themselves, for CSV files no built-in layout recognises.

A file with a header row is matched later by a blind index of that header. A file with no header
row (the user names its columns) is matched, like CIBC's, by its first line's shape: the same
number of columns, and a date and amount where the mapping expects them.
"""

from dataclasses import dataclass

from django.core.exceptions import ValidationError

from apps.core.crypto import blind_index

from .base import ParsedRow, normalise_header, parse_amount, parse_date

NAME = "column_mapping"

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
]
SAMPLE_ROWS = 3
# A header row has to appear within this many lines, like the built-in layouts' headers.
HEADER_SEARCH_LINES = 20

DESCRIPTION_WORDS = ("description", "memo", "payee", "merchant", "details", "name")
DEBIT_WORDS = ("debit", "withdrawal", "money out", "paid out")
CREDIT_WORDS = ("credit", "deposit", "money in", "paid in")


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
    mapping_id: object = None
    name = NAME
    bank = ""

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
            mapping_id=mapping.pk,
        )

    def matches(self, cells):
        if self.has_header:
            return header_hash(cells) == self.header_hash
        return len(trimmed(cells, self.column_count)) == self.column_count and (
            self.parse_row(cells) is not None
        )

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

    @property
    def column_count(self):
        return len(self.names)

    def columns(self):
        """(index, name, samples) per column."""
        return list(zip(range(self.column_count), self.names, self.samples, strict=True))

    def guess(self):
        """Initial mapping form values: the first column of dates, the description and amount
        columns by their names (or, with no header, by what's in them)."""
        from ..cleaning import collapse

        guess = {}
        names = [collapse(name).casefold() for name in self.names]
        for index, values in enumerate(self.samples):
            for fmt, _ in DATE_FORMATS:
                if values and all(parse_date(value, fmt) for value in values):
                    guess.setdefault("date_column", index)
                    guess.setdefault("date_format", fmt)
        numeric = [
            index
            for index, values in enumerate(self.samples)
            if index != guess.get("date_column")
            and values
            and all(parse_amount(value) is not None for value in values)
        ]
        text = [
            index
            for index, values in enumerate(self.samples)
            if index != guess.get("date_column") and index not in numeric and values
        ]

        def named(words):
            return next(
                (i for i, name in enumerate(names) if any(word in name for word in words)), None
            )

        description = named(DESCRIPTION_WORDS) if self.has_header else None
        if description is None and text:
            description = text[0]
        if description is not None:
            guess["description_column"] = description
        amount = named(("amount",)) if self.has_header else None
        debit, credit = named(DEBIT_WORDS), named(CREDIT_WORDS)
        if amount is not None:
            guess["amount_column"] = amount
            guess["amount_style"] = "negative_out"
        elif self.has_header and debit is not None and credit is not None and debit != credit:
            guess.update(amount_style="debit_credit", debit_column=debit, credit_column=credit)
        elif numeric:
            guess["amount_column"] = numeric[0]
            guess["amount_style"] = "negative_out"
        if self.has_header:
            currency = named(("currency",))
            if currency is not None:
                guess["currency_column"] = currency
        return guess


def preview(lines):
    """A Preview of CSV `lines` (lists of cells), or a ValidationError when there's neither a
    header row nor a first line that looks like a transaction."""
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
        if len(data) >= SAMPLE_ROWS:
            break
    if header is None and not data:
        raise ValidationError(
            "This file isn't a statement layout we recognise yet, and it has no header row or "
            "transactions we can find to map."
        )
    if header is None:
        count = max(len(trimmed(cells)) for cells in data)
        names = [f"Column {index + 1}" for index in range(count)]
    else:
        count = len(header)
        names = [
            strip_identifiers(cell.strip()) or f"Column {index + 1}"
            for index, cell in enumerate(header)
        ]
    samples = [[] for _ in range(count)]
    for cells in data:
        for index in range(count):
            value = strip_identifiers(cells[index].strip()) if index < len(cells) else ""
            if value:
                samples[index].append(value)
    return Preview(
        has_header=header is not None,
        names=names,
        samples=samples,
        header_hash=header_hash(header) if header is not None else "",
    )
