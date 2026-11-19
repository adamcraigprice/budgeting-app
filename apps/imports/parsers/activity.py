"""Brokerage activity exports (Milestone 12, docs/features/brokerage-activity-import.md): files
whose rows are trades and cash movements in an investment account, read into ActivityRows for
the investment ledger (apps/imports/activity.py), never into budget transactions.

The layouts come from wealth-sleuth's parsers and type maps, not from real files yet. Each is
recognised by its header row; a row whose date can't be read (an "As of ..." footer) is
skipped and counted, as wealth-sleuth's garbage-row check does.

A file is read as rows of cell strings by sniffing its bytes: an Excel `.xlsx` workbook
(Disnat's export, read with openpyxl from memory, read-only and with formulas as their cached
values), an HTML table (Qtrade's `.xls` export, which is HTML, read with the standard library's
html.parser) or CSV. Everything stays in memory; an old binary `.xls` is refused.
"""

import csv
import io
import re
import zipfile
from dataclasses import dataclass
from datetime import date as Date
from datetime import datetime, time
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser

import openpyxl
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
    layout: "WealthsimpleActivity | QtradeActivity | DisnatActivity"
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


# Disnat's account identifiers ("5MBWGB1", "5MBWGB1/5MBWGA3"), as wealth-sleuth matches them.
DISNAT_ACCOUNT_ID = re.compile(r"\s*5MB[A-Z0-9/]+\s*")


def strip_disnat_accounts(text):
    """Text with Disnat's account identifiers removed (whitespace collapsed)."""
    return " ".join(DISNAT_ACCOUNT_ID.sub(" ", text or "").split())


def clean_security_name(name):
    """wealth-sleuth's name cleanup: Disnat's transfer notes ("- TRSF ...") and its account
    identifier fragments removed."""
    name = " ".join((name or "").split())
    for marker in (" - TRSF ", " - CONT ", " - CONTRIBUTION"):
        index = name.upper().find(marker)
        if index > 0:
            name = name[:index]
    return strip_disnat_accounts(name)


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
        currency = cell("currency").upper()[:3] or self.default_currency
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


# wealth-sleuth's QTRADE_TYPE_MAP, as (InvestmentType, subtype), keyed by the Action column
# (upper case, spaces collapsed). Anything else is a confirmable "other" cash row.
QTRADE_TYPES = {
    "BUY": (InvestmentType.BUY, "buy"),
    "SELL": (InvestmentType.SELL, "sell"),
    "CASH RECEIPT": (InvestmentType.CASH, "deposit"),
    "US CASH DIVIDEND": (InvestmentType.CASH, "dividend"),
    "CDN CASH DIVIDEND": (InvestmentType.CASH, "dividend"),
    "DIVIDEND": (InvestmentType.CASH, "dividend"),
    "IRS WHT(TREATY)- POOL 2": (InvestmentType.FEE, "tax"),
    "IRS WHT": (InvestmentType.FEE, "tax"),
}


@dataclass(frozen=True)
class QtradeActivity:
    """Qtrade's account activity export: an HTML table saved as `.xls`, with wealth-sleuth's
    columns. The file has no currency column in wealth-sleuth's parser, so every row is CAD
    unless the file has a Currency column (then that row's currency is used)."""

    name: str = "qtrade_activity"
    bank: str = "Qtrade"
    brokerage: str = "qtrade"
    default_currency: str = "CAD"
    required: tuple[str, ...] = (
        "entry date",
        "settlement date",
        "action",
        "symbol",
        "description",
        "qty",
        "price",
        "comm.",
        "net amount",
    )

    def columns(self, cells):
        """{column: index} when `cells` is this layout's header row, else None."""
        names = [normalise_header(cell) for cell in cells]
        if not set(self.required) <= set(names):
            return None
        return {name: index for index, name in reversed(list(enumerate(names))) if name}

    def kind(self, action):
        return QTRADE_TYPES.get(" ".join(action.split()).upper(), OTHER)

    def parse_row(self, cells, columns):
        """An ActivityRow, or None for a line that isn't activity (a footer, an undated row)."""

        def cell(column):
            index = columns.get(column)
            return cells[index].strip() if index is not None and index < len(cells) else ""

        day = parse_date(cell("entry date"))
        amount = parse_decimal(cell("net amount"), places=2, limit=MAX_AMOUNT)
        if day is None:
            return None
        if amount is None:
            if cell("net amount") not in ("", "-"):
                return None
            amount = Decimal(0)
        quantity = parse_decimal(cell("qty")) or Decimal(0)
        commission = parse_decimal(cell("comm."), places=2, limit=MAX_AMOUNT)
        type_, subtype = self.kind(cell("action"))
        if type_ == InvestmentType.BUY:
            quantity = abs(quantity)
        elif type_ == InvestmentType.SELL:
            quantity = -abs(quantity)
        elif subtype == "deposit" and not quantity:
            # wealth-sleuth's rule: a cash movement's quantity is its size.
            quantity = abs(amount)
        symbol = cell("symbol") if is_security_symbol(cell("symbol")) else ""
        description = cell("description")
        return ActivityRow(
            date=day,
            settlement_date=parse_date(cell("settlement date")),
            type=type_,
            subtype=subtype,
            symbol=symbol,
            # The description names the security on a security's rows; a cash row has none.
            name=clean_security_name(description) if symbol else "",
            quantity=quantity,
            price=parse_decimal(cell("price")),
            amount=amount,
            fees=abs(commission or Decimal(0)),
            currency=cell("currency").upper()[:3] or self.default_currency,
            description=description,
        )


# wealth-sleuth's DISNAT_TYPE_MAP, as (InvestmentType, subtype), keyed by the Transaction Type
# column (upper case, spaces collapsed). Anything else is a confirmable "other" cash row.
DISNAT_TYPES = {
    "BUY": (InvestmentType.BUY, "buy"),
    "SELL": (InvestmentType.SELL, "sell"),
    "DIVIDEND": (InvestmentType.CASH, "dividend"),
    "TRUST DIVIDEND": (InvestmentType.CASH, "dividend"),
    "WITHHOLDING TAX": (InvestmentType.FEE, "tax"),
    "CONTRIBUTION": (InvestmentType.CASH, "deposit"),
    "DEPOSIT REC'D VIA CAISSE": (InvestmentType.CASH, "deposit"),
    "TRANSFER IN": (InvestmentType.TRANSFER, "transfer"),
    "TRANSFER OUT": (InvestmentType.TRANSFER, "transfer"),
    "INTERNAL TRANSFER": (InvestmentType.TRANSFER, "transfer"),
    "CANCELLATION": OTHER,
}
# The rows whose Quantity column is a real share count: on every other row Disnat repeats the
# position's size there (wealth-sleuth's rule), so it's ignored.
DISNAT_QUANTITY_TYPES = frozenset(
    {InvestmentType.BUY, InvestmentType.SELL, InvestmentType.TRANSFER}
)
NO_VALUE = ("", "-")


@dataclass(frozen=True)
class DisnatActivity:
    """Disnat's transaction history export (an Excel `.xlsx` workbook), with wealth-sleuth's
    columns. One account holds CAD and USD rows: a row's currency is its Price Currency, else its
    Account Currency, else CAD. Contributions and some dividends have no trade date ("-"); they
    are dated by their settlement date."""

    name: str = "disnat_activity"
    bank: str = "Disnat"
    brokerage: str = "disnat"
    default_currency: str = "CAD"
    required: tuple[str, ...] = (
        "trade date",
        "settlement date",
        "transaction type",
        "symbol",
        "description",
        "quantity",
        "price",
        "settlement amount",
    )

    def columns(self, cells):
        """{column: index} when `cells` is this layout's header row, else None."""
        names = [normalise_header(cell) for cell in cells]
        if not set(self.required) <= set(names):
            return None
        return {name: index for index, name in reversed(list(enumerate(names))) if name}

    def kind(self, transaction_type):
        return DISNAT_TYPES.get(" ".join(transaction_type.split()).upper(), OTHER)

    def currency(self, price_currency, account_currency):
        for value in (price_currency, account_currency):
            value = value.strip().upper()
            if value not in NO_VALUE:
                return value[:3]
        return self.default_currency

    def parse_row(self, cells, columns):
        """An ActivityRow, or None for a line that isn't activity (a footer, an undated row)."""

        def cell(column):
            index = columns.get(column)
            return cells[index].strip() if index is not None and index < len(cells) else ""

        settlement_date = parse_date(cell("settlement date"))
        if cell("trade date") in NO_VALUE:
            day = settlement_date
        else:
            day = parse_date(cell("trade date"))
        amount = parse_decimal(cell("settlement amount"), places=2, limit=MAX_AMOUNT)
        if day is None:
            return None
        if amount is None:
            if cell("settlement amount") not in NO_VALUE:
                return None
            amount = Decimal(0)
        type_, subtype = self.kind(cell("transaction type"))
        quantity = Decimal(0)
        if type_ in DISNAT_QUANTITY_TYPES:
            quantity = parse_decimal(cell("quantity")) or Decimal(0)
        transaction_type = " ".join(cell("transaction type").split()).upper()
        if type_ == InvestmentType.BUY or transaction_type == "TRANSFER IN":
            quantity = abs(quantity)
        elif type_ == InvestmentType.SELL or transaction_type == "TRANSFER OUT":
            quantity = -abs(quantity)
        elif subtype == "deposit":
            # wealth-sleuth's rule: a cash movement's quantity is its size.
            quantity = abs(amount)
        commission = parse_decimal(cell("commission paid"), places=2, limit=MAX_AMOUNT)
        symbol = cell("symbol") if is_security_symbol(cell("symbol")) else ""
        return ActivityRow(
            date=day,
            settlement_date=settlement_date,
            type=type_,
            subtype=subtype,
            symbol=symbol,
            # The description names the security on a security's rows; a cash row has none.
            name=clean_security_name(cell("description")) if symbol else "",
            quantity=quantity,
            price=parse_decimal(cell("price")),
            amount=amount,
            fees=abs(commission or Decimal(0)),
            currency=self.currency(cell("price currency"), cell("account currency")),
            # Disnat's account identifiers go here; card and account numbers go in staging.
            description=strip_disnat_accounts(cell("description")),
        )


WEALTHSIMPLE_ACTIVITY = WealthsimpleActivity()
QTRADE_ACTIVITY = QtradeActivity()
DISNAT_ACTIVITY = DisnatActivity()
LAYOUTS = [WEALTHSIMPLE_ACTIVITY, QTRADE_ACTIVITY, DISNAT_ACTIVITY]
BY_NAME = {layout.name: layout for layout in LAYOUTS}
HTML_LAYOUTS = "Qtrade's activity export"
XLSX_LAYOUTS = "Disnat's activity export"


def decode(data):
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


# An old binary Excel workbook (an OLE2 compound file), not Qtrade's HTML-table `.xls`.
LEGACY_XLS_MAGIC = b"\xd0\xcf\x11\xe0"


# An `.xlsx` workbook is a zip archive. Its unpacked parts are capped so a small file can't
# expand into a huge one (a real 3,000-row export is a few MB of XML).
XLSX_MAGIC = b"PK\x03\x04"
MAX_XLSX_UNPACKED_BYTES = 32 * 1024 * 1024
# The most rows and columns read from a sheet. openpyxl pads every row out to the size the
# sheet's <dimension> tag claims and yields a blank row for every gap, so a tiny crafted file
# could otherwise ask for a million rows of 16,384 cells.
MAX_XLSX_ROWS = 10_000
MAX_XLSX_COLUMNS = 64
UNREADABLE_XLSX = "This Excel file can't be read. Download Disnat's activity export again."


def is_xlsx(data):
    return data.startswith(XLSX_MAGIC)


def _xlsx_cell(value):
    """A cell's value as text: dates as ISO dates (with the time when there is one), numbers in
    their shortest exact form (never through float arithmetic), text with whitespace collapsed."""
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == time() else value.isoformat(" ")
    if isinstance(value, Date):
        return value.isoformat()
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float):
        return str(Decimal(repr(value)))
    return " ".join(str(value).split())


def xlsx_rows(data):
    """The rows of an `.xlsx` workbook's active sheet as lists of cell strings, read from
    memory (read-only, formulas as their cached values), so a caller can stop early."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            unpacked = sum(part.file_size for part in archive.infolist())
    except zipfile.BadZipFile as error:
        raise ValidationError(UNREADABLE_XLSX) from error
    if unpacked > MAX_XLSX_UNPACKED_BYTES:
        raise ValidationError("This Excel file is too large once unpacked to import.")
    try:
        workbook = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as error:  # openpyxl raises many kinds for a damaged or other zip file
        raise ValidationError(UNREADABLE_XLSX) from error
    try:
        sheet = workbook.active or workbook.worksheets[0]
        columns = min(sheet.max_column or MAX_XLSX_COLUMNS, MAX_XLSX_COLUMNS)
        for count, values in enumerate(
            sheet.iter_rows(values_only=True, max_row=MAX_XLSX_ROWS + 1, max_col=columns)
        ):
            if count >= MAX_XLSX_ROWS:
                raise ValidationError(
                    f"This Excel file has more than {MAX_XLSX_ROWS:,} rows. "
                    "Export a shorter date range and import it in parts."
                )
            yield [_xlsx_cell(value) for value in values]
    except ValidationError:
        raise
    except Exception as error:
        raise ValidationError(UNREADABLE_XLSX) from error
    finally:
        workbook.close()


def is_html(data):
    """True when the file is markup (it starts with `<` after whitespace or a BOM), as Qtrade's
    `.xls` export is."""
    return decode(data[:1024]).lstrip("\ufeff \t\r\n").startswith("<")


class _TableReader(HTMLParser):
    """Collects the rows of every table in a document as lists of cell strings (whitespace
    collapsed, entities decoded, a cell spanning columns padded with empty cells)."""

    SKIPPED = frozenset({"script", "style", "head", "title"})

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows = []
        self.row = None
        self.cell = None
        self.span = 1
        self.skipping = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIPPED:
            self.skipping += 1
        elif tag == "tr":
            self._end_row()
            self.row = []
        elif tag in ("td", "th"):
            self._end_cell()
            if self.row is None:
                self.row = []
            self.cell = []
            span = dict(attrs).get("colspan") or "1"
            self.span = min(int(span), 50) if span.isdigit() and int(span) > 0 else 1
        elif tag == "br" and self.cell is not None:
            self.cell.append(" ")

    def handle_endtag(self, tag):
        if tag in self.SKIPPED:
            self.skipping = max(0, self.skipping - 1)
        elif tag in ("td", "th"):
            self._end_cell()
        elif tag in ("tr", "table"):
            self._end_row()

    def handle_data(self, data):
        if self.cell is not None and not self.skipping:
            self.cell.append(data)

    def _end_cell(self):
        if self.cell is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.row.extend([""] * (self.span - 1))
            self.cell = None

    def _end_row(self):
        self._end_cell()
        if self.row is not None:
            self.rows.append(self.row)
            self.row = None

    def close(self):
        super().close()
        self._end_row()


def html_rows(data, chunk=64 * 1024):
    """The table rows of an HTML file, read incrementally so a caller can stop early."""
    text = decode(data)
    reader = _TableReader()
    for start in range(0, len(text), chunk):
        reader.feed(text[start : start + chunk])
        yield from reader.rows
        reader.rows = []
    reader.close()
    yield from reader.rows


def _lines(data):
    return csv.reader(io.StringIO(decode(data)))


def parse(data, max_rows):
    """The file's activity rows when its header is an activity layout's, else None (it's then
    read as a statement). Raises ValidationError for an activity file that can't be imported,
    for an HTML or Excel file that isn't an activity export (no statement layout is either) and
    for a legacy binary `.xls`."""
    if data.startswith(LEGACY_XLS_MAGIC):
        raise ValidationError(
            "This is an older binary Excel (.xls) workbook, which can't be read. Save it as an "
            "Excel workbook (.xlsx) or CSV and import that, or download Qtrade's or Disnat's "
            "activity export as it comes."
        )
    xlsx = is_xlsx(data)
    html = not xlsx and is_html(data)
    if xlsx:
        source = xlsx_rows(data)
    elif html:
        source = html_rows(data)
    else:
        source = _lines(data)
    layout = columns = None
    rows, skipped = [], 0
    try:
        for line_number, cells in enumerate(source):
            # Blank lines count towards the header search too, so a file of blank rows ends it.
            if layout is None and line_number >= HEADER_SEARCH_LINES:
                break
            if not any(cell.strip() for cell in cells):
                continue
            if layout is None:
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
    finally:
        if hasattr(source, "close"):  # an Excel reader's workbook is closed
            source.close()
    if layout is None:
        if xlsx:
            raise ValidationError(
                "This Excel file isn't an activity export we recognise. "
                f"Supported Excel files: {XLSX_LAYOUTS}."
            )
        if html:
            raise ValidationError(
                "This web page or HTML file isn't an activity export we recognise. "
                f"Supported HTML files: {HTML_LAYOUTS}."
            )
        return None
    if not rows:
        raise ValidationError("This file has no activity rows in it.")
    return ActivityResult(layout=layout, rows=rows, skipped=skipped)
