"""Turns a statement file's bytes into transaction rows, in memory.

Lines before the header (BMO's "valid as of" line) and lines that aren't transactions (blank
lines, summaries, totals, investment trades) are dropped here, before anything else sees them.
Layouts with a header row are found by that header; headerless ones (CIBC) by the shape of the
file's first line.
"""

import csv
import io
from dataclasses import dataclass

from django.core.exceptions import ValidationError

from .base import CSVLayout, DebitCreditLayout, ParsedRow
from .bmo import BMO_BANK, BMO_CREDIT_CARD
from .cibc import CIBC_BANK, CIBC_CREDIT_CARD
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

SUPPORTED = "BMO, CIBC and Wealthsimple CSV exports"

# The header has to appear within this many lines.
HEADER_SEARCH_LINES = 20
# Keeps a confirm well inside Vercel's 300s limit.
MAX_ROWS = 3000


@dataclass
class ParseResult:
    layout: CSVLayout | DebitCreditLayout
    rows: list[ParsedRow]
    skipped: int  # lines after the header that weren't transactions


def decode(data):
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def parse(data):
    """Detects the layout and returns its rows; raises ValidationError when it can't."""
    layout, rows, skipped, first_line = None, [], 0, True
    try:
        for line_number, cells in enumerate(csv.reader(io.StringIO(decode(data)))):
            blank = not any(cell.strip() for cell in cells)
            if layout is None:
                if line_number >= HEADER_SEARCH_LINES:
                    break
                if blank:
                    continue
                layout = detect(cells, first_line)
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
        layout = None
    if layout is None:
        raise ValidationError(
            f"This file isn't a statement layout we recognise yet. Supported so far: {SUPPORTED}."
        )
    if not rows:
        raise ValidationError("This file has no transactions in it.")
    return ParseResult(layout=layout, rows=rows, skipped=skipped)


def detect(cells, first_line):
    """The layout whose header this line is, or, for the file's first line only, the headerless
    layout it's a row of."""
    for layout in LAYOUTS:
        if (layout.has_header or first_line) and layout.matches(cells):
            return layout
    return None
