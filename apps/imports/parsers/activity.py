"""Brokerage activity exports (Milestone 12, docs/features/brokerage-activity-import.md): files
whose rows are trades and cash movements in an investment account, read into ActivityRows for
the investment ledger (apps/imports/activity.py), never into budget transactions.

The layouts come from wealth-sleuth's parsers and type maps, not from real files yet. Each is
recognised by its header row; a row whose date can't be read (an "As of ..." footer) is
skipped and counted, as wealth-sleuth's garbage-row check does.
"""

import csv
import io
import re
from dataclasses import dataclass
from datetime import date as Date
from datetime import datetime
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError

from apps.banking.models import InvestmentType, SecurityType

from .base import MAX_AMOUNT, normalise_header

# The header has to appear within this many lines.
HEADER_SEARCH_LINES = 20
# Quantities and prices are stored with 8 places (banking.models.quantity_field).
MAX_PLACES = 8
MAX_QUANTITY = Decimal("1e16")
DATE_FORMATS = ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%m/%d/%Y", "%d-%b-%y")


@dataclass
class ActivityRow:
    """One row of an activity file, normalised by its parser. `amount` is the cash effect on
    the account (negative is cash out: a buy); `quantity` is positive for a buy, negative for
    a sell (as Plaid's), and keeps the file's sign for transfers and share-count changes."""

    date: Date
    type: str  # InvestmentType
    amount: Decimal
    currency: str
    subtype: str = ""
    settlement_date: Date | None = None
    symbol: str = ""
    name: str = ""
    quantity: Decimal = Decimal(0)
    price: Decimal | None = None
    fees: Decimal = Decimal(0)
    description: str = ""


@dataclass
class ActivityResult:
    layout: "WealthsimpleActivity"
    rows: list[ActivityRow]
    skipped: int  # lines after the header that weren't activity (footers, undated rows)


def parse_date(text):
    text = (text or "").strip()
    for date_format in DATE_FORMATS:
        try:
            return datetime.strptime(text, date_format).date()
        except ValueError:
            continue
    return None


def parse_decimal(text, places=MAX_PLACES, limit=MAX_QUANTITY):
    """A Decimal with at most `places` places, or None (empty, "-" or not a number)."""
    text = (text or "").strip().replace(",", "").replace("$", "")
    if text in ("", "-"):
        return None
    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1]
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    if not value.is_finite() or abs(value) >= limit:
        return None
    if value.as_tuple().exponent < -places:
        value = value.quantize(Decimal(1).scaleb(-places))
    return -value if negative else value


def normalise_symbol(symbol):
    """wealth-sleuth's canonical symbol, for matching securities across brokerages: `.TO`
    (Wealthsimple's TSX suffix), `-U` and `-C` (Disnat's currency suffixes) dropped. Note that
    Wealthsimple's `CASH` is the Global X high-interest savings ETF, not cash."""
    symbol = " ".join((symbol or "").split()).upper()
    for suffix in (".TO", "-U", "-C"):
        if symbol.endswith(suffix) and len(symbol) > len(suffix):
            return symbol[: -len(suffix)]
    return symbol


def is_security_symbol(symbol):
    """False for the placeholders cash-only rows carry ("" or "-")."""
    symbol = (symbol or "").strip()
    return bool(symbol) and symbol != "-"


def clean_security_name(name):
    """wealth-sleuth's name cleanup: Disnat's transfer notes ("- TRSF ...") and its account
    identifier fragments removed."""
    name = " ".join((name or "").split())
    for marker in (" - TRSF ", " - CONT ", " - CONTRIBUTION"):
        index = name.upper().find(marker)
        if index > 0:
            name = name[:index]
    return re.sub(r"\s*5MB[A-Z0-9/]+\s*", " ", name).strip()


def security_type(name):
    """The asset class a name suggests: "ETF" or "TRUST" is an ETF, anything else equity (a
    CDR keeps "CDR" in its name)."""
    name = (name or "").upper()
    if "ETF" in name or "TRUST" in name:
        return SecurityType.ETF
    return SecurityType.EQUITY


# wealth-sleuth's WEALTHSIMPLE_TYPE_MAP, as (InvestmentType, subtype). Keys are
# "ACTIVITY_TYPE/SUB_TYPE" (tried first) or "ACTIVITY_TYPE". MoneyMovement rows with a negative
# net cash amount are withdrawals whatever their subtype (wealth-sleuth's sign rule).
WEALTHSIMPLE_TYPES = {
    "TRADE/BUY": (InvestmentType.BUY, "buy"),
    "TRADE/SELL": (InvestmentType.SELL, "sell"),
    "DIVIDEND": (InvestmentType.CASH, "dividend"),
    "INTEREST": (InvestmentType.CASH, "interest"),
    "TAX": (InvestmentType.FEE, "tax"),
    "MONEYMOVEMENT/EFT_IN": (InvestmentType.CASH, "deposit"),
    "MONEYMOVEMENT/EFT": (InvestmentType.CASH, "deposit"),
    "MONEYMOVEMENT/E_TRFIN": (InvestmentType.CASH, "deposit"),
    "MONEYMOVEMENT/TRANSFER": (InvestmentType.TRANSFER, "transfer"),
    "MONEYMOVEMENT/TRANSFER_TF": (InvestmentType.TRANSFER, "transfer"),
}
# Corporate actions with no cash amount change the share count (a split); with one, and
# anything the map doesn't know, they're "other" cash rows the review shows as such.
CORPORATE_ACTIONS = frozenset({"CORPORATEACTION", "LEGACYCORPORATEACTION"})
OTHER = (InvestmentType.CASH, "other")


@dataclass(frozen=True)
class WealthsimpleActivity:
    """Wealthsimple's activity export (the CSV of every trade and cash movement), with
    wealth-sleuth's columns. Columns beyond these (a description, an account number) are
    allowed; only the description is read, and identifiers are stripped from it later."""

    name: str = "wealthsimple_activity"
    bank: str = "Wealthsimple"
    brokerage: str = "wealthsimple"
    default_currency: str = "CAD"
    required: tuple[str, ...] = (
        "effective_date",
        "activity_type",
        "activity_sub_type",
        "symbol",
        "name",
        "quantity",
        "unit_price",
        "commission",
        "net_cash_amount",
        "currency",
    )

    def columns(self, cells):
        """{column: index} when `cells` is this layout's header row, else None."""
        names = [normalise_header(cell) for cell in cells]
        if not set(self.required) <= set(names):
            return None
        return {name: index for index, name in reversed(list(enumerate(names))) if name}

    def kind(self, activity_type, sub_type, amount, quantity):
        activity_type = activity_type.strip().upper()
        sub_type = sub_type.strip().upper()
        if activity_type == "MONEYMOVEMENT" and amount < 0:
            return InvestmentType.CASH, "withdrawal"
        if sub_type and f"{activity_type}/{sub_type}" in WEALTHSIMPLE_TYPES:
            return WEALTHSIMPLE_TYPES[f"{activity_type}/{sub_type}"]
        if activity_type in WEALTHSIMPLE_TYPES:
            return WEALTHSIMPLE_TYPES[activity_type]
        if activity_type in CORPORATE_ACTIONS and not amount and quantity:
            return InvestmentType.TRANSFER, "split"
        return OTHER

    def parse_row(self, cells, columns):
        """An ActivityRow, or None for a line that isn't activity (a footer, an undated row)."""

        def cell(column):
            index = columns.get(column)
            return cells[index].strip() if index is not None and index < len(cells) else ""

        day = parse_date(cell("effective_date"))
        amount = parse_decimal(cell("net_cash_amount"), places=2, limit=MAX_AMOUNT)
        if day is None:
            return None
        if amount is None:
            if cell("net_cash_amount") not in ("", "-"):
                return None
            amount = Decimal(0)
        quantity = parse_decimal(cell("quantity")) or Decimal(0)
        price = parse_decimal(cell("unit_price"))
        commission = parse_decimal(cell("commission"), places=2, limit=MAX_AMOUNT)
        type_, subtype = self.kind(
            cell("activity_type"), cell("activity_sub_type"), amount, quantity
        )
        if type_ == InvestmentType.BUY:
            quantity = abs(quantity)
        elif type_ == InvestmentType.SELL:
            quantity = -abs(quantity)
        elif subtype in ("deposit", "withdrawal") and not quantity:
            # wealth-sleuth's rule: a cash movement's quantity is its size.
            quantity = abs(amount)
        currency = cell("currency").upper() or self.default_currency
        symbol = cell("symbol")
        return ActivityRow(
            date=day,
            settlement_date=parse_date(cell("settlement_date")),
            type=type_,
            subtype=subtype,
            symbol=symbol if is_security_symbol(symbol) else "",
            name=clean_security_name(cell("name")),
            quantity=quantity,
            price=price,
            amount=amount,
            fees=abs(commission or Decimal(0)),
            currency=currency,
            description=cell("description"),
        )


WEALTHSIMPLE_ACTIVITY = WealthsimpleActivity()
LAYOUTS = [WEALTHSIMPLE_ACTIVITY]
BY_NAME = {layout.name: layout for layout in LAYOUTS}


def _lines(data):
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
    return csv.reader(io.StringIO(text))


def parse(data, max_rows):
    """The file's activity rows when its header is an activity layout's, else None (it's then
    read as a statement). Raises ValidationError for an activity file that can't be imported."""
    layout = columns = None
    rows, skipped = [], 0
    try:
        for line_number, cells in enumerate(_lines(data)):
            if not any(cell.strip() for cell in cells):
                continue
            if layout is None:
                if line_number >= HEADER_SEARCH_LINES:
                    return None
                for candidate in LAYOUTS:
                    columns = candidate.columns(cells)
                    if columns is not None:
                        layout = candidate
                        break
                continue
            row = layout.parse_row(cells, columns)
            if row is None:
                skipped += 1
                continue
            rows.append(row)
            if len(rows) > max_rows:
                raise ValidationError(
                    f"This file has more than {max_rows:,} activity rows. "
                    "Export a shorter date range and import it in parts."
                )
    except csv.Error:
        return None
    if layout is None:
        return None
    if not rows:
        raise ValidationError("This file has no activity rows in it.")
    return ActivityResult(layout=layout, rows=rows, skipped=skipped)
