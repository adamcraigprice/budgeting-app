"""PDF statements, read in memory with pdfplumber and turned into lines of cells, so the rest
of the import pipeline reads them like a CSV file.

No bank publishes its PDF layout, so the reader is generic: on each page it finds the
transaction table's header row by its column names (a date column and an amount, withdrawal
or deposit column), drops everything above it (addresses, account numbers, summaries), and
splits every line below it into the header's columns by position. A line with no date and no
amount just under a transaction continues that transaction's description. A page with no
header reuses the last page's columns. Dates are written as ISO dates, a missing year taken
from the latest full date on the first page (the statement's closing or due date), and
amounts as plain signed numbers.

When the header names the date, description and amount columns, `layout_for` reads the table
by itself. Otherwise the lines go to the column-mapping screen like an unknown CSV's. The
`pdf_layout` command prints a statement's masked structure, to tune this against real files.
Statement PDFs are never sent to an LLM.
"""

import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from statistics import median

from django.core.exceptions import ValidationError

from . import details as account_details
from .mapped import CREDIT_WORDS, DEBIT_WORDS, DESCRIPTION_WORDS, MappedLayout, header_hash

# Keeps a statement's parse well inside Vercel's 300s limit.
MAX_PAGES = 60
# Words whose tops are this close (in points) are on the same line.
LINE_TOLERANCE = 3
# Letters further apart than this fraction of the font size are separate words. Some statements
# (BMO's) have no space characters, only gaps, which pdfplumber's fixed 3pt default joins up.
WORD_GAP_RATIO = 0.15
# A gap wider than this many average character widths starts a new cell.
CELL_GAP_CHARS = 1.6
# A continuation line starts at most this many line heights below the line it continues.
CONTINUATION_GAP = 0.9

UNREADABLE = "This PDF couldn't be read. Check it's a statement downloaded from your bank."
PASSWORD = "This PDF is password-protected. Download it again without a password, or export a CSV."

DATE_WORDS = ("date",)
AMOUNT_WORDS = ("amount",)
# Substrings of a header cell naming money out or in; the mapping form's words plus the
# PDF statement wordings ("Withdrawals ($)", "Amounts deducted from your account ($)").
PDF_DEBIT_WORDS = (*DEBIT_WORDS, "withdraw", "charges", "deducted")
PDF_CREDIT_WORDS = (*CREDIT_WORDS, "deposit", "added")
BALANCE_WORDS = ("balance",)
# Rows with a date and an amount that aren't transactions.
SUMMARY_DESCRIPTIONS = (
    "opening balance",
    "closing balance",
    "balance forward",
    "balance brought forward",
    "previous balance",
    "previous statement balance",
    "new balance",
    "total",
    "totals",
    "subtotal",
    "opening totals",
    "closing totals",
)
# Minus signs statements print instead of a hyphen (Wealthsimple's "–$12.00").
MINUS_SIGNS = str.maketrans({"\u2212": "-", "\u2013": "-", "\u2014": "-"})

FULL_DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%m/%d/%Y",
    "%b %d, %Y",
    "%B %d, %Y",
    "%b %d %Y",
    "%B %d %Y",
    "%d %b %Y",
    "%d %B %Y",
    "%d-%b-%Y",
)
# Month first, as Canadian statements print them ("Oct 2", "OCT 02", "Oct. 2", "10/02").
YEARLESS_DATE_FORMATS = ("%b %d", "%B %d", "%d %b", "%d %B", "%m/%d")
FULL_DATE = re.compile(
    r"\b(?:\d{4}-\d{2}-\d{2}|\d{4}/\d{2}/\d{2}|\d{1,2}/\d{1,2}/\d{4}"
    r"|[A-Za-z]{3,9}\.? \d{1,2},? \d{4}|\d{1,2} [A-Za-z]{3,9}\.? \d{4}|\d{1,2}-[A-Za-z]{3}-\d{4})\b"
)
AMOUNT = re.compile(
    r"^(?P<open>\()?(?P<minus>-)?\s?\$?\s?(?P<number>\d{1,3}(?:,\d{3})*|\d+)\.(?P<cents>\d{2})"
    r"(?P<close>\))?\s?(?P<suffix>-|CR)?$",
    re.IGNORECASE,
)
OTHER_BANK = "pdf_statement"
# ImportBatch.parser values for PDFs read without a mapping, and the bank each one names.
PARSER_BANKS = {
    "bmo_pdf": "BMO",
    "cibc_pdf": "CIBC",
    "wealthsimple_pdf": "Wealthsimple",
    OTHER_BANK: "",
}
# "Closing balance", "New balance on Oct 31", "Total amount owing": what the account holds or
# owes at the end of the statement.
CLOSING_BALANCE = re.compile(
    r"\b(?:closing|new|ending|current|statement)\s+(?:account\s+|statement\s+)?balance\b"
    r"|\btotal\s+(?:amount\s+)?(?:owing|owed)\b",
    re.IGNORECASE,
)
PRINTED_AMOUNT = re.compile(
    r"(?:-\s?)?\$?\s?(?<![\d,.])(?:\d{1,3}(?:,\d{3})+|\d++)\.\d{2}(?!\d)(?:\s?CR\b|-(?!\d))?",
    re.IGNORECASE,
)
CARD_WORDS = re.compile(r"\b(?:minimum payment|credit limit|available credit)\b", re.IGNORECASE)
# A statement's end is at most this long after its last transaction (a due date is later).
STATEMENT_TAIL_DAYS = 31


def is_pdf(data):
    return data[:1024].lstrip().startswith(b"%PDF-")


@dataclass
class Word:
    text: str
    x0: float
    x1: float
    top: float
    bottom: float

    @property
    def char_width(self):
        return (self.x1 - self.x0) / max(len(self.text), 1)


@dataclass
class Line:
    page: int
    words: list[Word]

    @property
    def top(self):
        return min(word.top for word in self.words)

    @property
    def bottom(self):
        return max(word.bottom for word in self.words)

    @property
    def height(self):
        return self.bottom - self.top

    @property
    def text(self):
        return " ".join(word.text for word in self.words)

    def cells(self, gap):
        """Runs of words no more than `gap` apart, as (text, x0, x1)."""
        cells = []
        for word in self.words:
            if cells and word.x0 - cells[-1][2] <= gap:
                text, x0, _ = cells[-1]
                cells[-1] = (f"{text} {word.text}", x0, word.x1)
            else:
                cells.append((word.text, word.x0, word.x1))
        return cells


@dataclass
class Column:
    label: str
    x0: float
    x1: float


@dataclass
class Table:
    """A statement's transaction table: the header's labels (None when no page had one) and
    the lines below it, split into those columns, dates and amounts normalised."""

    labels: list[str] | None
    lines: list[list[str]] = field(default_factory=list)
    parser: str = OTHER_BANK
    columns: list[Column] = field(default_factory=list)
    end: date | None = None  # the date a missing year is counted back from
    bank: str = ""
    # Text lines (cells joined by \\x1f) that aren't transactions, read for the account's details
    # and never kept: page 1's, and every line about a balance.
    printed: list[str] = field(default_factory=list)

    def all_lines(self):
        return ([self.labels] if self.labels else []) + self.lines


def read_pages(data):
    """[(page number, [Word])] for each page, or a ValidationError."""
    import pdfplumber

    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            if len(pdf.pages) > MAX_PAGES:
                raise ValidationError(
                    f"This PDF has more than {MAX_PAGES} pages. "
                    "Import it in parts, or export a CSV."
                )
            return [
                (
                    number,
                    [
                        Word(w["text"], w["x0"], w["x1"], w["top"], w["bottom"])
                        for w in page.extract_words(x_tolerance_ratio=WORD_GAP_RATIO)
                    ],
                )
                for number, page in enumerate(pdf.pages, start=1)
            ]
    except ValidationError:
        raise
    except Exception as error:
        # pdfminer wraps its errors; a password one anywhere in the chain means encrypted.
        cause = error
        while cause is not None:
            if "password" in type(cause).__name__.casefold():
                raise ValidationError(PASSWORD) from None
            cause = cause.__cause__ or cause.__context__
        raise ValidationError(UNREADABLE) from None


def group_lines(page, words):
    """The page's words grouped into lines, top to bottom, each left to right."""
    lines = []
    for word in sorted(words, key=lambda w: (w.top, w.x0)):
        if lines and abs(word.top - lines[-1].words[0].top) <= LINE_TOLERANCE:
            lines[-1].words.append(word)
        else:
            lines.append(Line(page, [word]))
    for line in lines:
        line.words.sort(key=lambda w: w.x0)
    return lines


def cell_gap(lines):
    widths = [word.char_width for line in lines for word in line.words]
    return CELL_GAP_CHARS * (median(widths) if widths else 5)


def words_of(text):
    return re.sub(r"[^a-z ]", " ", text.casefold()).split()


def has_any(text, substrings):
    text = " ".join(words_of(text))
    return any(substring in text for substring in substrings)


def is_header(line, gap, below=None, above=None):
    """A line with no dates or amounts in it naming a date column and an amount column (or
    with the amount column's name on the line just `above`, a two-line header's first line),
    or a date column and two more when the line `below` it starts with a date (a table whose
    amount column has a name we don't know, for the mapping screen)."""
    cells = [text for text, _, _ in line.cells(gap)]
    if len(cells) < 2 or any(parse_date(cell, None) or parse_amount(cell) for cell in cells):
        return False
    if not any(has_any(cell, DATE_WORDS) for cell in cells):
        return False
    names = list(cells)
    if above is not None and above.page == line.page and line.top - above.bottom <= line.height:
        names += [text for text, _, _ in above.cells(gap)]
    if any(has_any(name, AMOUNT_WORDS + PDF_DEBIT_WORDS + PDF_CREDIT_WORDS) for name in names):
        return True
    return (
        len(cells) >= 3
        and below is not None
        and below.page == line.page
        and parse_date(below.cells(gap)[0][0], date.max) is not None
    )


def headers(lines, gap):
    """The indexes of the header lines."""
    return {
        index
        for index, line in enumerate(lines)
        if is_header(
            line,
            gap,
            below=lines[index + 1] if index + 1 < len(lines) else None,
            above=lines[index - 1] if index else None,
        )
    }


def header_columns(line, above, gap):
    """The header's columns, with words from a first header line just above (a two-line
    "Trans / date", "Post / date" header) put in front of the labels they sit over: at least
    two of them, each over a column of its own."""
    columns = [Column(text, x0, x1) for text, x0, x1 in line.cells(gap)]
    if above is not None and line.top - above.bottom <= line.height:
        placed = [(cell, column_over(columns, cell[1], cell[2])) for cell in above.cells(gap)]
        over = [column for _, column in placed]
        if len(placed) >= 2 and None not in over and len(set(map(id, over))) == len(over):
            for (text, x0, x1), column in placed:
                column.label = f"{text} {column.label}"
                column.x0, column.x1 = min(column.x0, x0), max(column.x1, x1)
    return columns


def column_over(columns, x0, x1):
    """The column a cell spanning x0..x1 overlaps most, or None when it overlaps none."""
    best, best_overlap = None, 0
    for column in columns:
        overlap = min(x1, column.x1) - max(x0, column.x0)
        if overlap > best_overlap:
            best, best_overlap = column, overlap
    return best


def column_for(columns, x0, x1):
    """The column a cell belongs to: the one it overlaps most, else the nearest."""
    column = column_over(columns, x0, x1)
    if column is not None:
        return column
    return min(columns, key=lambda c: max(c.x0 - x1, x0 - c.x1))


def split(line, columns, gap):
    """The line's text per column, and where each column's text starts (None when empty)."""
    texts, starts = [""] * len(columns), [None] * len(columns)
    for text, x0, x1 in line.cells(gap):
        index = columns.index(column_for(columns, x0, x1))
        texts[index] = f"{texts[index]} {text}".strip()
        if starts[index] is None:
            starts[index] = x0
    return texts, starts


def find_end(lines, today):
    """The latest full date printed on the first page, not more than a year from today."""
    found = []
    for line in lines:
        if line.page != 1:
            break
        for match in FULL_DATE.finditer(line.text):
            day = parse_date(match.group(), None)
            if day and day <= today + timedelta(days=366):
                found.append(day)
    return max(found, default=today)


def parse_date(text, end):
    """The date in `text` (the whole of it), or None. A date with no year gets the year that
    puts it on or before `end`; with `end` None, only dates with a year parse."""
    text = " ".join(text.replace(".", " ").split())
    # "Sep26" (no space between month and day), and "Sept" for Python's "Sep".
    text = re.sub(r"(?<=[A-Za-z])(?=\d)", " ", text)
    text = re.sub(r"(?i)\bsept\b", "Sep", text)
    for fmt in FULL_DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    if end is None:
        return None
    for fmt in YEARLESS_DATE_FORMATS:
        for year in (end.year, end.year - 1):
            try:
                day = datetime.strptime(f"{text} {year}", f"{fmt} %Y").date()
            except ValueError:
                continue
            if day <= end:
                return day
    return None


def parse_amount(text):
    """`text` as a plain signed number ("1,234.56 CR" is "-1234.56"), or None."""
    match = AMOUNT.match(text.strip().translate(MINUS_SIGNS))
    if match is None or bool(match["open"]) != bool(match["close"]):
        return None
    number = f"{match['number'].replace(',', '')}.{match['cents']}"
    negative = bool(match["open"] or match["minus"] or match["suffix"])
    return f"-{number}" if negative else number


def normalise(texts, end):
    """Dates as ISO dates and amounts as plain numbers; other cells unchanged."""
    cells = []
    for text in texts:
        day = parse_date(text, end) if text else None
        amount = parse_amount(text) if text and day is None else None
        cells.append(day.isoformat() if day else amount if amount is not None else text)
    return cells


def is_data(texts, end):
    return any(text and (parse_date(text, end) or parse_amount(text)) for text in texts)


def read(data, today=None):
    """The statement's Table, or a ValidationError for a PDF that can't be read."""
    today = today or date.today()
    lines = [line for number, words in read_pages(data) for line in group_lines(number, words)]
    if not lines:
        raise ValidationError(
            "This PDF has no text in it (it may be a scan). Download the statement from your "
            "bank again, or export a CSV."
        )
    gap = cell_gap(lines)
    table = Table(labels=None, end=find_end(lines, today))
    header_lines = headers(lines, gap)
    table.bank = bank_of(lines, header_lines, gap, table.end)
    table.parser = next(
        (name for name, bank in PARSER_BANKS.items() if bank and bank == table.bank), OTHER_BANK
    )
    table.printed = printed(lines, gap, table.end)
    header_pages = {lines[index].page for index in header_lines}
    columns, previous, previous_line, page, last_dates = None, None, None, 0, None
    for index, line in enumerate(lines):
        if line.page != page:
            page, on_page_header, previous = line.page, False, None
        if not on_page_header and page in header_pages:
            if index in header_lines:
                above = lines[index - 1] if index and lines[index - 1].page == page else None
                page_columns = header_columns(line, above, gap)
                if table.labels is None:
                    table.labels = [column.label for column in page_columns]
                    table.columns = page_columns
                columns = page_columns
                on_page_header = True
            continue  # everything above the table's header
        if columns is None:
            # No header on any page so far: only lines that start with a date, split by gaps.
            texts = [text for text, _, _ in line.cells(gap)]
            if not parse_date(texts[0], table.end):
                continue
            starts = None
        else:
            texts, starts = split(line, columns, gap)
        if is_data(texts, table.end):
            previous, previous_starts = normalise(texts, table.end), starts
            previous_line = line
            dates = [i for i, text in enumerate(texts) if text and parse_date(text, table.end)]
            if dates:
                last_dates = {i: previous[i] for i in dates}
            elif last_dates and starts is not None:
                # A row with an amount but no date has the date of the row above (CIBC prints
                # each date once).
                for i, day in last_dates.items():
                    if i < len(previous) and not previous[i]:
                        previous[i] = day
            table.lines.append(previous)
        elif (
            previous is not None
            and starts is not None
            and sum(1 for text in texts if text) == 1
            and line.top - previous_line.bottom <= CONTINUATION_GAP * previous_line.height
            and continues(starts, previous_starts)
        ):
            # The description wraps onto this line.
            column = next(i for i, start in enumerate(starts) if start is not None)
            previous[column] = f"{previous[column]} {texts[column]}".strip()
            previous_line = line
        else:
            previous = None
    return table


def is_transaction(line, gap, end):
    """True for a line that starts with a date, as a transaction does."""
    return parse_date(line.cells(gap)[0][0], end) is not None


def bank_of(lines, header_lines, gap, end):
    """Whose statement this is: the bank named above the first page's transaction table, else
    the one named most in the lines that aren't transactions (a footer), else the one named most
    on page 1. A transfer "from BMO" on another bank's statement doesn't make it BMO's."""
    first_header = min(header_lines, default=0)
    above = lines[:first_header] if lines[first_header].page == 1 else []
    others = [line for line in lines if not is_transaction(line, gap, end)]
    first_page = [line for line in lines if line.page == 1]
    for group in (above, others, first_page):
        if bank := account_details.bank_named(line.text for line in group):
            return bank
    return ""


def printed(lines, gap, end):
    return [
        "\x1f".join(text for text, _, _ in line.cells(gap)).translate(MINUS_SIGNS)
        for line in lines
        if (line.page == 1 and not is_transaction(line, gap, end))
        or CLOSING_BALANCE.search(line.text)
    ]


def details(table, rows):
    """The Details the statement prints about its account: its bank, type, the last 4 digits of
    its number, and the closing balance on the statement's own date."""
    text = "\n".join(table.printed)
    savings = re.search(r"\bsavings\b", text, re.IGNORECASE)
    chequing = re.search(r"\bchequing\b", text, re.IGNORECASE)
    if CARD_WORDS.search(text):
        account_type = account_details.CREDIT_CARD
    elif savings and chequing:
        account_type = ""  # "Ask about our savings rates" on a chequing statement: no telling
    elif savings:
        account_type = account_details.SAVINGS
    elif chequing:
        account_type = account_details.CHEQUING
    else:
        account_type = ""
    balance = printed_balance(table.printed)
    ends = statement_date(text, rows) if balance is not None else None
    return account_details.Details(
        bank=table.bank,
        account_type=account_type,
        last4=account_details.printed_last4(table.printed),
        balance=balance,
        balance_date=ends,
        covers_to=ends,
    )


def printed_balance(lines):
    """The first amount after the last closing balance named in `lines` (a summary at the top is
    repeated, or corrected, by the table's own last line), or None."""
    found = None
    for line in lines:
        if name := CLOSING_BALANCE.search(line):
            if amount := PRINTED_AMOUNT.search(line, name.end()):
                found = Decimal(parse_amount(amount.group()))
    return found


def statement_date(text, rows):
    """The statement's closing date: the first full date printed on or after the last
    transaction's, else the last transaction's own (a payment due date is weeks later)."""
    last = max(row.date for row in rows)
    found = [day for match in FULL_DATE.finditer(text) if (day := parse_date(match.group(), None))]
    return min(
        (day for day in found if last <= day <= last + timedelta(days=STATEMENT_TAIL_DAYS)),
        default=last,
    )


def continues(starts, previous_starts):
    """True when a line's only text starts where the line above's text in that column did, as
    a wrapped description does (a footer under the table starts somewhere else)."""
    column = next(i for i, start in enumerate(starts) if start is not None)
    above = previous_starts[column]
    return above is not None and abs(starts[column] - above) <= LINE_TOLERANCE


@dataclass(frozen=True)
class PDFLayout(MappedLayout):
    """A PDF statement's table read by its header's column names: the date column (the
    transaction date over the posting date), the description and the amount columns."""

    name: str = OTHER_BANK
    bank: str = ""

    def parse_row(self, cells):
        row = super().parse_row(cells)
        if row is None or row.description.casefold().rstrip(":") in SUMMARY_DESCRIPTIONS:
            return None
        return row


def layout_for(table, debt=False):
    """The PDFLayout reading `table`, or None when its header doesn't name the columns.
    A single amount column counts money out as negative, except on a debt account's statement
    (purchases positive, payments "CR"), where the sign flips."""
    if not table.labels:
        return None
    labels = [" ".join(words_of(label)) for label in table.labels]

    def first(match, exclude=()):
        return next(
            (i for i, label in enumerate(labels) if match(label) and i not in exclude), None
        )

    dates = [i for i, label in enumerate(labels) if has_any(label, DATE_WORDS)]
    if not dates:
        return None
    date_column = next((i for i in dates if "trans" in labels[i]), dates[0])
    taken = set(dates)
    balance = {i for i, label in enumerate(labels) if has_any(label, BALANCE_WORDS)}
    amount = first(lambda label: has_any(label, AMOUNT_WORDS), taken | balance)
    debit = first(lambda label: has_any(label, PDF_DEBIT_WORDS), taken | balance)
    credit = first(lambda label: has_any(label, PDF_CREDIT_WORDS), taken | balance | {debit})
    if amount is not None and (debit is None or credit is None):
        amounts = {"amount_style": "positive_out" if debt else "negative_out"}
        amounts["amount_column"] = amount
    elif debit is not None and credit is not None:
        amounts = {"amount_style": "debit_credit", "debit_column": debit, "credit_column": credit}
    else:
        return None
    used = taken | balance | {amount, debit, credit}
    description = first(lambda label: has_any(label, DESCRIPTION_WORDS), used)
    if description is None:
        description = first(lambda label: True, used)
    if description is None:
        return None
    return PDFLayout(
        has_header=True,
        header_hash=header_hash(table.labels),
        balance_column=min(balance, default=None),
        column_count=len(table.labels),
        date_column=date_column,
        description_column=description,
        date_format="%Y-%m-%d",
        name=table.parser,
        bank=PARSER_BANKS[table.parser],
        **amounts,
    )
