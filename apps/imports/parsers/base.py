"""What a statement parser produces, and the column-based CSV layout most banks fit."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

# Amounts are money_field(): 14 digits, 2 places.
MAX_AMOUNT = Decimal("1e12")


@dataclass(frozen=True)
class ParsedRow:
    """A transaction row: the only things kept from a statement line."""

    date: date
    amount: Decimal  # negative is money out, whatever the file's own convention
    description: str  # the bank's text, before identifiers are stripped
    currency: str = ""  # only when the file says, so it can be checked against the account


def normalise_header(cell):
    return " ".join(cell.strip().strip("'\"").split()).casefold()


def parse_amount(text):
    """A Decimal with at most 2 places, or None. "1,234.50", "$12", "(12.00)" all parse."""
    text = text.strip().replace(",", "").replace("$", "")
    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1]
    try:
        amount = Decimal(text)
    except InvalidOperation:
        return None
    if not amount.is_finite() or amount.as_tuple().exponent < -2 or abs(amount) >= MAX_AMOUNT:
        return None
    return -amount if negative else amount


@dataclass(frozen=True)
class CSVLayout:
    """A CSV export recognised by its header row. Only the date, amount, description (and, when
    set, type and currency) columns are ever read; every other column (card numbers, item
    numbers, balances) is ignored."""

    name: str  # an ImportBatch.parser value
    bank: str  # shown on the review, and compared with the account's institution
    header: tuple[str, ...]  # normalised, in order
    date_column: str
    amount_column: str
    description_column: str
    date_format: str = "%Y%m%d"
    # True when the file shows money out as positive (credit card purchases).
    flip_sign: bool = False
    # Rows whose type column holds one of these (upper case) aren't transactions to import.
    type_column: str = ""
    skip_types: frozenset[str] = frozenset()
    currency_column: str = ""
    has_header = True

    def matches(self, cells):
        cells = [normalise_header(cell) for cell in cells]
        while cells and not cells[-1]:
            cells.pop()
        return tuple(cells) == self.header

    def cell(self, cells, column):
        """The stripped cell under `column`, or None when the line is too short."""
        index = self.header.index(column)
        return cells[index].strip() if index < len(cells) else None

    def parse_row(self, cells):
        """A ParsedRow, or None for a line that isn't a transaction (a summary, a total)."""
        text = {
            column: self.cell(cells, column)
            for column in (self.date_column, self.amount_column, self.description_column)
        }
        if None in text.values():
            return None
        if self.type_column and (self.cell(cells, self.type_column) or "").upper() in (
            self.skip_types
        ):
            return None
        day = parse_date(text[self.date_column], self.date_format)
        amount = parse_amount(text[self.amount_column])
        if day is None or amount is None:
            return None
        if self.flip_sign:
            amount = -amount
        currency = ""
        if self.currency_column:
            currency = (self.cell(cells, self.currency_column) or "").upper()
        return ParsedRow(
            date=day, amount=amount, description=text[self.description_column], currency=currency
        )


@dataclass(frozen=True)
class DebitCreditLayout:
    """A CSV export with no header row: date, description, debit, credit, then optionally one
    more column (a masked card number, never read). Recognised by its first line's shape."""

    name: str
    bank: str
    date_format: str = "%Y-%m-%d"
    # True when the fifth column must be filled (credit cards), False when it must be absent.
    extra_column: bool = False
    has_header = False

    def matches(self, cells):
        return self.parse_row(cells) is not None

    def parse_row(self, cells):
        cells = [cell.strip() for cell in cells]
        while len(cells) > 4 and not cells[-1]:
            cells.pop()
        if len(cells) != (5 if self.extra_column else 4):
            return None
        day = parse_date(cells[0], self.date_format)
        debit, credit = cells[2], cells[3]
        # Exactly one of the two amount columns is filled.
        if day is None or bool(debit) == bool(credit):
            return None
        amount = parse_amount(debit or credit)
        if amount is None:
            return None
        return ParsedRow(date=day, amount=-amount if debit else amount, description=cells[1])


def parse_date(text, date_format):
    try:
        return datetime.strptime(text, date_format).date()
    except ValueError:
        return None
