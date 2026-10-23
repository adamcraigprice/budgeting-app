"""Turns a statement file's bytes into transaction rows, in memory.

Lines before the header (BMO's "valid as of" line) and lines that aren't transactions (blank
lines, summaries, totals) are dropped here, before anything else sees them.
"""

import csv
import io
from dataclasses import dataclass

from django.core.exceptions import ValidationError

from .base import CSVLayout, ParsedRow
from .bmo import BMO_BANK, BMO_CREDIT_CARD

LAYOUTS = [BMO_BANK, BMO_CREDIT_CARD]

# The header has to appear within this many lines.
HEADER_SEARCH_LINES = 20
# Keeps a confirm well inside Vercel's 300s limit.
MAX_ROWS = 3000


@dataclass
class ParseResult:
    layout: CSVLayout
    rows: list[ParsedRow]
    skipped: int  # lines after the header that weren't transactions


def decode(data):
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def parse(data):
    """Detects the layout and returns its rows; raises ValidationError when it can't."""
    layout, rows, skipped = None, [], 0
    try:
        for line_number, cells in enumerate(csv.reader(io.StringIO(decode(data)))):
            if layout is None:
                if line_number >= HEADER_SEARCH_LINES:
                    break
                layout = next((each for each in LAYOUTS if each.matches(cells)), None)
                continue
            if not any(cell.strip() for cell in cells):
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
            "This file isn't a statement layout we recognise yet. "
            "Supported so far: BMO bank account and BMO credit card CSV exports."
        )
    if not rows:
        raise ValidationError("This file has no transactions in it.")
    return ParseResult(layout=layout, rows=rows, skipped=skipped)
