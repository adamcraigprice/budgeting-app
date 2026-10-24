"""What a statement parser produces, and the column-based CSV layout most banks fit."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

# Amounts are money_field(): 14 digits, 2 places.
MAX_AMOUNT = Decimal("1e12")


@dataclass(frozen=True)
class ParsedRow:
    """A transaction row: the only three things kept from a statement line."""

    date: date
    amount: Decimal  # negative is money out, whatever the file's own convention
    description: str  # the bank's text, before identifiers are stripped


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
    """A CSV export recognised by its header row. Only the date, amount and description columns
    are ever read; every other column (card numbers, item numbers) is ignored."""

    name: str  # an ImportBatch.parser value
    header: tuple[str, ...]  # normalised, in order
    date_column: str
    amount_column: str
    description_column: str
    date_format: str = "%Y%m%d"
    # True when the file shows money out as positive (credit card purchases).
    flip_sign: bool = False

    def matches(self, cells):
        cells = [normalise_header(cell) for cell in cells]
        while cells and not cells[-1]:
            cells.pop()
        return tuple(cells) == self.header

    def columns(self):
        return tuple(
            self.header.index(name)
            for name in (self.date_column, self.amount_column, self.description_column)
        )

    def parse_row(self, cells):
        """A ParsedRow, or None for a line that isn't a transaction (a summary, a total)."""
        date_index, amount_index, description_index = self.columns()
        if len(cells) <= max(date_index, amount_index, description_index):
            return None
        try:
            day = datetime.strptime(cells[date_index].strip(), self.date_format).date()
        except ValueError:
            return None
        amount = parse_amount(cells[amount_index])
        if amount is None:
            return None
        if self.flip_sign:
            amount = -amount
        return ParsedRow(date=day, amount=amount, description=cells[description_index].strip())
