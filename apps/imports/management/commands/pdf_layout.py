"""Prints a PDF statement's structure with its contents masked, to tune the PDF reader
(parsers/pdf.py) against a real statement without anyone seeing what's in it.

Every digit becomes 9 and every letter x or X, except in a short list of words statements use
for their tables (column names, bank names, "Opening balance") and month names followed by a
day. Words that are also common names (Price, Cash, May, June) are never kept on their own.
Run it on your own computer and paste the output; the statement is read in memory, and only
the masked output is written (to the screen, or to --output as UTF-8).
"""

import re
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.imports.parsers import pdf

KEPT_WORDS = frozenset(
    """
    date dates trans transaction transactions posting posted post description details
    amount amounts withdrawal withdrawals withdrawn deposit deposits deposited debit debits
    credit credits balance opening closing total subtotal previous new forward brought
    payment payments purchase purchases charges charge fees fee interest statement period
    from to ending ended page of reference ref no activity cheques cheque paid in out money
    summary your the and or account type cad usd currency spend categories category
    cr dr bank montreal bmo cibc wealthsimple mastercard visa chequing savings tfsa rrsp fhsa
    """.split()
)
# Kept only just before a day ("Sep 26", "Oct. 2", "Sep26"), since several are also names.
MONTHS = frozenset(
    """
    jan feb mar apr may jun jul aug sep sept oct nov dec january february march april june
    july august september october november december
    """.split()
)
BEFORE_A_DAY = re.compile(r"\.?\s?\d")


def mask(text):
    """`text` with digits and letters masked, except kept words (any case, any punctuation)."""

    def word(match):
        token = match.group()
        if token.casefold() in KEPT_WORDS:
            return token
        if token.casefold() in MONTHS and BEFORE_A_DAY.match(text, match.end()):
            return token
        return re.sub(r"[a-z]", "x", re.sub(r"[A-Z]", "X", re.sub(r"\d", "9", token)))

    return re.sub(r"[A-Za-z]+|\d+", word, text)


def shape(text):
    """What a normalised cell holds, without its value."""
    if not text:
        return "-"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return "date"
    if re.fullmatch(r"-?\d+\.\d{2}", text):
        return "-amount" if text.startswith("-") else "amount"
    return f"text({len(text.split())} words)"


class Command(BaseCommand):
    help = (
        "Print a PDF statement's layout with its contents masked (digits to 9, letters to x), "
        "and what the PDF reader makes of it, to paste when tuning the reader."
    )

    def add_arguments(self, parser):
        parser.add_argument("path", type=Path, help="The statement PDF.")
        parser.add_argument(
            "--output",
            type=Path,
            help="Write the masked output to this file as UTF-8 instead of the screen (avoids "
            "Windows PowerShell's encoding of redirected output).",
        )

    def handle(self, *args, path, output=None, **options):
        try:
            data = path.read_bytes()
        except OSError as error:
            raise CommandError(f"Can't read {path}: {error.strerror}.") from None
        if not pdf.is_pdf(data):
            raise CommandError(f"{path} isn't a PDF.")
        try:
            pages = pdf.read_pages(data)
            table = pdf.read(data)
        except ValidationError as error:
            raise CommandError(" ".join(error.messages)) from None
        lines = [line for number, words in pages for line in pdf.group_lines(number, words)]
        gap = pdf.cell_gap(lines)
        header_lines = pdf.headers(lines, gap)
        out = []
        write = out.append
        write(f"Pages: {len(pages)}. Cell gap: {gap:.1f}pt.")
        for index, line in enumerate(lines):
            if line.top == min(other.top for other in lines if other.page == line.page):
                write(f"\n--- Page {line.page} ---")
            mark = "H" if index in header_lines else " "
            cells = "  ".join(
                f"[{x0:.0f}-{x1:.0f}] {mask(text)}" for text, x0, x1 in line.cells(gap)
            )
            write(f"{mark} y={line.top:6.1f} h={line.height:4.1f}  {cells}")
        write("\n--- What the reader made of it ---")
        write(f"Bank: {pdf.PARSER_BANKS[table.parser] or 'not recognised'} ({table.parser}).")
        write(f"Missing years counted back from: {table.end:%B %Y}.")
        if table.labels:
            columns = ", ".join(
                f"{index}: {mask(c.label)} [{c.x0:.0f}-{c.x1:.0f}]"
                for index, c in enumerate(table.columns)
            )
            write(f"Header: {columns}")
        else:
            write("Header: none found (only lines starting with a date were kept).")
        for debt in (False, True):
            layout = pdf.layout_for(table, debt=debt)
            account = "a debt account" if debt else "other accounts"
            if layout is None:
                write(f"Layout for {account}: none, so the column-mapping screen would ask.")
                continue
            amounts = (
                f"amount column {layout.amount_column}"
                if layout.amount_column is not None
                else f"money out column {layout.debit_column}, in {layout.credit_column}"
            )
            write(
                f"Layout for {account}: date column {layout.date_column}, description column "
                f"{layout.description_column}, {amounts} ({layout.amount_style})."
            )
        write(f"Lines read below the header: {len(table.lines)}")
        for cells in table.lines:
            write("  " + " | ".join(shape(text) for text in cells))
        if output is None:
            self.stdout.write("\n".join(out))
            return
        try:
            output.write_text("\n".join(out) + "\n", encoding="utf-8")
        except OSError as error:
            raise CommandError(f"Can't write {output}: {error.strerror}.") from None
        self.stdout.write(f"Masked layout written to {output}. Check it before sharing.")
