"""Turns a statement file's bytes into transaction rows, in memory.

Lines before the header (BMO's "valid as of" line) and lines that aren't transactions (blank
lines, summaries, totals, investment trades) are dropped here, before anything else sees them.
Layouts with a header row are found by that header; headerless ones (CIBC) by the shape of the
file's first line. The user's own column mappings (mapped.py) are tried after the built-in
layouts, and a file nothing recognises raises UnknownLayout with a preview to map it from.

A PDF statement is first turned into lines of cells by pdf.py (everything above its transaction
table already dropped) and read the same way, by the layout its header names or a mapping.
"""

import csv
import io
from dataclasses import dataclass

from django.core.exceptions import ValidationError

from . import activity, pdf
from .base import CSVLayout, DebitCreditLayout, ParsedRow
from .bmo import BMO_BANK, BMO_CREDIT_CARD
from .cibc import CIBC_BANK, CIBC_CREDIT_CARD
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
    "BMO, CIBC and Wealthsimple CSV exports, Wealthsimple, Qtrade and Disnat activity exports, "
    "and PDF statements"
)
UNRECOGNISED = (
    f"This file isn't a statement layout we recognise yet. Supported so far: {SUPPORTED}."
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
    layout: CSVLayout | DebitCreditLayout | MappedLayout  # or a pdf.PDFLayout
    rows: list[ParsedRow]
    skipped: int  # lines after the header that weren't transactions


def decode(data):
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def lines(data):
    return csv.reader(io.StringIO(decode(data)))


def bank_for(parser):
    """The bank an ImportBatch.parser value names, or ""."""
    if parser in pdf.PARSER_BANKS:
        return pdf.PARSER_BANKS[parser]
    if parser in activity.BY_NAME:
        return activity.BY_NAME[parser].bank
    layout = BY_NAME.get(parser)
    return layout.bank if layout else ""


def parse(data, mappings=(), layouts=None, debt=False):
    """Detects the layout and returns its rows; raises ValidationError when it can't (an
    UnknownLayout when the file could be mapped). `mappings` are the user's ColumnMappings, tried
    after the built-in layouts; `layouts` replaces both (reading a file with a new mapping).
    `debt` says the file is for a debt account, which decides a PDF's single amount column's
    sign."""
    if pdf.is_pdf(data):
        table = pdf.read(data)
        source = table.all_lines()
        builtin = [layout] if (layout := pdf.layout_for(table, debt)) else []
    else:
        table, source, builtin = None, lines(data), LAYOUTS
    if layouts is None:
        layouts = builtin + [MappedLayout.from_mapping(mapping) for mapping in mappings]
    layout, rows, skipped, first_line = None, [], 0, True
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
            row = layout.parse_row(cells)
            if row is None:
                skipped += 1
                continue
            rows.append(row)
            if len(rows) > MAX_ROWS:
                raise ValidationError(
                    f"This file has more than {MAX_ROWS:,} transactions. "
                    "Export a shorter date range and import it in parts."
                )
    except csv.Error:
        raise ValidationError(UNRECOGNISED) from None
    if layout is None:
        raise UnknownLayout(preview(table.all_lines()) if table else preview_of(data))
    if not rows:
        raise NoRows()
    return ParseResult(layout=layout, rows=rows, skipped=skipped)


def preview_of(data):
    """The Preview a mapping is made from; a ValidationError when the file can't be mapped."""
    if pdf.is_pdf(data):
        return preview(pdf.read(data).all_lines())
    try:
        return preview(lines(data))
    except csv.Error:
        raise ValidationError(UNRECOGNISED) from None


def detect(cells, first_line, layouts=LAYOUTS):
    """The layout whose header this line is, or, for the file's first line only, the headerless
    layout it's a row of."""
    for layout in layouts:
        if (layout.has_header or first_line) and layout.matches(cells):
            return layout
    return None
