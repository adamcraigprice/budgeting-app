"""Turns a statement file's bytes into transaction rows, in memory.

Lines before the header (BMO's "valid as of" line) and lines that aren't transactions (blank
lines, summaries, totals, investment trades) are dropped here, before anything else sees them.
Layouts with a header row are found by that header; headerless ones (CIBC) by the shape of the
file's first line. The user's own column mappings (mapped.py) are tried after the built-in
layouts, and a file nothing recognises raises UnknownLayout with a preview to map it from.

An OFX file (ofx.py: Quicken, QuickBooks or Microsoft Money downloads) is one documented format
for every bank. A PDF statement is first turned into lines of cells by pdf.py (everything above
its transaction table already dropped) and read the same way, by the layout its header names or
a mapping.
"""

import csv
import io
from collections import Counter
from dataclasses import dataclass, field, replace

from django.core.exceptions import ValidationError

from . import activity, ofx, pasted, pdf
from .base import CSVLayout, DebitCreditLayout, ParsedRow
from .bmo import BMO_BANK, BMO_CREDIT_CARD
from .cibc import CIBC_BANK, CIBC_CREDIT_CARD
from .details import Details, closing
from .mapped import MappedLayout, preview
from .wealthsimple import WEALTHSIMPLE_CASH, WEALTHSIMPLE_INVESTMENT

LAYOUTS = [
    BMO_BANK,
    BMO_CREDIT_CARD,
    CIBC_BANK,
    CIBC_CREDIT_CARD,
    WEALTHSIMPLE_CASH,
    WEALTHSIMPLE_INVESTMENT,
]
BY_NAME = {layout.name: layout for layout in LAYOUTS}

SUPPORTED = (
    "Quicken, QuickBooks and OFX downloads from any bank, CSV exports (BMO, CIBC and "
    "Wealthsimple by themselves, any other after a quick check of its columns), PDF statements, "
    "and Wealthsimple, Qtrade and Disnat activity exports"
)
UNRECOGNISED = (
    "We don't recognise this kind of file. Download the statement from your bank as Quicken "
    "(QFX), CSV or PDF."
)

# The header has to appear within this many lines.
HEADER_SEARCH_LINES = 20
# Keeps a confirm well inside Vercel's 300s limit.
MAX_ROWS = 3000


class UnknownLayout(ValidationError):
    """No layout recognises the file, but it can be mapped: `preview` has its columns."""

    def __init__(self, preview):
        super().__init__(
            "This file isn't a statement layout we recognise yet. Tell us which column is which "
            "and it will be read that way from now on."
        )
        self.preview = preview


class NoRows(ValidationError):
    def __init__(self):
        super().__init__("This file has no transactions in it.")


@dataclass
class ParseResult:
    layout: CSVLayout | DebitCreditLayout | MappedLayout | ofx.OFXLayout  # or a pdf.PDFLayout
    rows: list[ParsedRow]
    skipped: int  # lines after the header that weren't transactions
    details: Details = field(default_factory=Details)


def lines(data, copied=False):
    """The text's lines as lists of cells. `copied` says it was pasted, not dropped as a file."""
    text = activity.decode(data)
    if found := pasted.rows(text):
        return found
    cells = csv.reader(io.StringIO(text), delimiter=delimiter(text))
    if not copied:
        return cells
    try:
        return pasted.table(cells)
    except csv.Error:
        raise ValidationError(UNRECOGNISED) from None


def delimiter(text):
    """What separates the file's columns: a comma, unless more of the first lines are split by
    tabs (rows pasted from a bank's web page) or semicolons (French exports)."""
    split = Counter()
    for line in [line for line in text.splitlines()[:100] if line.strip()][:HEADER_SEARCH_LINES]:
        split.update({mark: 1 for mark in ",\t;" if line.count(mark) >= 2})
    return max(",\t;", key=lambda mark: split[mark])


def bank_for(parser):
    """The bank an ImportBatch.parser value names, or ""."""
    if parser in pdf.PARSER_BANKS:
        return pdf.PARSER_BANKS[parser]
    if parser in activity.BY_NAME:
        return activity.BY_NAME[parser].bank
    if parser == ofx.NAME:
        return ""  # any bank's; ParseResult.details says which
    layout = BY_NAME.get(parser)
    return layout.bank if layout else ""


def parse(data, mappings=(), layouts=None, debt=False, copied=False):
    """Detects the layout and returns its rows; raises ValidationError when it can't (an
    UnknownLayout when the file could be mapped). `mappings` are the user's ColumnMappings, tried
    after the built-in layouts; `layouts` replaces both (reading a file with a new mapping).
    `debt` says the file is for a debt account, which decides a PDF's single amount column's
    sign and how the closing balance reads (owed, not held). `copied` says it's pasted text."""
    if ofx.is_ofx(data):
        layout, rows, skipped, details = ofx.parse(activity.decode(data), MAX_ROWS)
        if not rows:
            raise NoRows()
        return ParseResult(layout=layout, rows=rows, skipped=skipped, details=details)
    if pdf.is_pdf(data):
        table = pdf.read(data)
        source = table.all_lines()
        builtin = [layout] if (layout := pdf.layout_for(table, debt)) else []
    else:
        table, source, builtin = None, lines(data, copied), LAYOUTS
        if isinstance(source, pasted.Rows):
            # A copied row whose balance is blank has the shape of a bank's file with no header.
            builtin = [layout for layout in LAYOUTS if layout.has_header]
    if layouts is None:
        layouts = builtin + [MappedLayout.from_mapping(mapping) for mapping in mappings]
    layout, rows, skipped, first_line = None, [], 0, True
    steps, last4 = [], ""
    try:
        for line_number, cells in enumerate(source):
            blank = not any(cell.strip() for cell in cells)
            if layout is None:
                if line_number >= HEADER_SEARCH_LINES:
                    break
                if blank:
                    continue
                layout = detect(cells, first_line, layouts)
                first_line = False
                if layout is None or layout.has_header:
                    continue
            if blank:
                continue
            if step := layout.step(cells):
                steps.append(step)
            row = layout.parse_row(cells)
            if row is None:
                skipped += 1
                continue
            rows.append(row)
            last4 = last4 or layout.last4(cells)
            if len(rows) > MAX_ROWS:
                raise ValidationError(
                    f"This file has more than {MAX_ROWS:,} transactions. "
                    "Export a shorter date range and import it in parts."
                )
    except csv.Error:
        raise ValidationError(UNRECOGNISED) from None
    if layout is None:
        raise UnknownLayout(preview(table.all_lines()) if table else preview_of(data, copied))
    if not rows:
        raise NoRows()
    details = file_details(layout, rows, last4, closing(steps, debt), table)
    return ParseResult(layout=layout, rows=rows, skipped=skipped, details=details)


def file_details(layout, rows, last4, closed, table):
    """The file's Details: what a PDF prints about its account, over what the rows' own columns
    say (their running balance, a card number, a currency)."""
    details = pdf.details(table, rows) if table else Details()
    currencies = {row.currency for row in rows if row.currency}
    balance, balance_date = closed or (None, None)
    return replace(
        details,
        bank=details.bank or layout.bank,
        account_type=details.account_type or layout.account_type,
        last4=details.last4 or last4,
        currency=currencies.pop() if len(currencies) == 1 else "",
        balance=details.balance if details.balance is not None else balance,
        balance_date=details.balance_date if details.balance is not None else balance_date,
    )


def preview_of(data, copied=False):
    """The Preview a mapping is made from; a ValidationError when the file can't be mapped."""
    if pdf.is_pdf(data):
        return preview(pdf.read(data).all_lines())
    try:
        return preview(lines(data, copied))
    except csv.Error:
        raise ValidationError(UNRECOGNISED) from None


def detect(cells, first_line, layouts=LAYOUTS):
    """The layout whose header this line is, or, for the file's first line only, the headerless
    layout it's a row of."""
    for layout in layouts:
        if (layout.has_header or first_line) and layout.matches(cells):
            return layout
    return None
