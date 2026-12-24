"""What a statement parser produces, and the column-based CSV layout most banks fit."""

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from .details import RunningBalance, is_card_number, last4

# Amounts are money_field(): 14 digits, 2 places.
MAX_AMOUNT = Decimal("1e12")
# Dashes printed as minus signs (pasted web pages and PDFs), and spaces inside numbers.
PRINTED_CHARACTERS = str.maketrans(
    {"\u2212": "-", "\u2013": "-", "\u2014": "-", "\u00a0": None, "\u202f": None}
)
# "1 234,56" and "12,34": a comma before exactly two final digits is a decimal comma (French
# exports), never a thousands separator, which is always followed by three.
DECIMAL_COMMA = re.compile(r"^(?P<whole>[-+(]*\d[\d ]*),(?P<cents>\d{2})(?P<end>\)?)$")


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
    """A Decimal with at most 2 places, or None. "1,234.50", "$12", "(12.00)", "−$12.00" and
    "1 234,56 $" all parse."""
    text = text.translate(PRINTED_CHARACTERS).replace("$", "").strip()
    if french := DECIMAL_COMMA.match(text):
        text = f"{french['whole'].replace(' ', '')}.{french['cents']}{french['end']}"
    text = text.replace(",", "")
    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1]
    try:
        amount = Decimal(text)
    except InvalidOperation:
        return None
    if not amount.is_finite() or abs(amount) >= MAX_AMOUNT:
        return None
    if amount.as_tuple().exponent < -2:
        # "-45.6700" is -45.67; a real third decimal isn't money.
        cents = amount.quantize(Decimal("0.01"))
        if cents != amount:
            return None
        amount = cents
    return -amount if negative else amount


@dataclass(frozen=True)
class CSVLayout:
    """A CSV export recognised by its header row. Only the date, amount, description (and, when
    set, type, currency and running balance) columns are kept; a card number column is only read
    for its last 4 digits (details.last4), and every other column is ignored."""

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
    balance_column: str = ""
    # Holds the number the account is known by (a credit card's own number).
    number_column: str = ""
    account_type: str = ""  # an AccountType value, when the layout is only used for one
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

    def step(self, cells):
        """The line's RunningBalance, or None. Lines that aren't imported (trades) count too:
        they move the balance."""
        if not self.balance_column:
            return None
        return running_balance(
            self.cell(cells, self.date_column),
            self.date_format,
            self.cell(cells, self.amount_column),
            self.cell(cells, self.balance_column),
            self.flip_sign,
        )

    def last4(self, cells):
        return last4(self.cell(cells, self.number_column)) if self.number_column else ""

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
    more column (a masked card number, read for its last 4 digits only). Recognised by its first
    line's shape."""

    name: str
    bank: str
    date_format: str = "%Y-%m-%d"
    # True when the fifth column must hold a card number (credit cards), False when it must be
    # absent.
    extra_column: bool = False
    account_type: str = ""
    has_header = False

    def matches(self, cells):
        return self.parse_row(cells) is not None

    def parse_row(self, cells):
        cells = [cell.strip() for cell in cells]
        while len(cells) > 4 and not cells[-1]:
            cells.pop()
        if len(cells) != (5 if self.extra_column else 4):
            return None
        # Another bank's fifth column is a running balance.
        if self.extra_column and not is_card_number(cells[4]):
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

    def step(self, cells):
        return None

    def last4(self, cells):
        return last4(cells[4]) if self.extra_column and len(cells) > 4 else ""


def running_balance(day, date_format, amount, balance, flip_sign=False):
    """A RunningBalance from a line's cells, or None when any of them isn't there."""
    day = parse_date(day or "", date_format)
    amount, balance = parse_amount(amount or ""), parse_amount(balance or "")
    if None in (day, amount, balance):
        return None
    return RunningBalance(day, -amount if flip_sign else amount, balance)


def parse_date(text, date_format):
    try:
        return datetime.strptime(text, date_format).date()
    except ValueError:
        return None
