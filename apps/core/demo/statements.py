"""The demo user's bank statements: Alex, a Waterloo co-op student, from two months before their
last co-op term to yesterday, as the files BMO, CIBC and Wealthsimple export (CSV, and a
Wealthsimple PDF). Everything is fake and dated relative to `today`, so the demo stays fresh.

The terms follow the university's four-month blocks: the block holding today is a school term,
the block before it the co-op work term (Toronto), and the history starts two months into the
school term before that. The same `today` always gives the same rows (a seeded random walk, all
in Decimal cents), so a sample file written for the import video matches what was imported."""

import csv
import io
import random
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")
SEED = 2026

# Statement formats (the layouts in apps/imports/parsers).
BMO_BANK = "bmo_bank"
CIBC_CARD = "cibc_credit_card"
WEALTHSIMPLE_CASH = "wealthsimple_cash"
WEALTHSIMPLE_INVESTMENT = "wealthsimple_investment"

SEASONS = {1: "Winter", 5: "Spring", 9: "Fall"}
EMPLOYER = "Maple Robotics"

# Days of overlap between the current month's statement and last month's, so a new file always
# shows a few rows as already imported.
OVERLAP_DAYS = 3


@dataclass(frozen=True)
class AccountSpec:
    key: str
    name: str
    type: str
    currency: str
    institution: str
    opening: Decimal  # the balance the day before the history starts (owed, for a card)
    format: str
    slug: str


ACCOUNTS = (
    AccountSpec(
        "chequing",
        "BMO Student Chequing",
        "chequing",
        "CAD",
        "BMO",
        Decimal("3200.00"),
        BMO_BANK,
        "bmo-chequing",
    ),
    AccountSpec(
        "visa",
        "CIBC Student Visa",
        "credit_card",
        "CAD",
        "CIBC",
        Decimal("0.00"),
        CIBC_CARD,
        "cibc-visa",
    ),
    AccountSpec(
        "cash",
        "Wealthsimple Cash",
        "savings",
        "CAD",
        "Wealthsimple",
        Decimal("1600.00"),
        WEALTHSIMPLE_CASH,
        "wealthsimple-cash",
    ),
    AccountSpec(
        "usd",
        "BMO US Dollar Account",
        "savings",
        "USD",
        "BMO",
        Decimal("180.00"),
        BMO_BANK,
        "bmo-usd",
    ),
    AccountSpec(
        "tfsa",
        "Wealthsimple TFSA",
        "tfsa",
        "CAD",
        "Wealthsimple",
        Decimal("0.00"),
        WEALTHSIMPLE_INVESTMENT,
        "wealthsimple-tfsa",
    ),
)
ACCOUNT = {spec.key: spec for spec in ACCOUNTS}

# The current month's files left for the import video (`seed_demo --hold-back-samples`).
SAMPLE_ACCOUNTS = ("chequing", "visa", "cash")
# Written as a PDF, the rest as CSV.
PDF_SAMPLES = ("cash",)

# TFSA securities: ticker, name, price the month the history starts, quarterly dividend a unit.
SECURITIES = {
    "XEQT": ("iShares Core Equity ETF Portfolio", Decimal("31.40"), Decimal("0.21")),
    "VFV": ("Vanguard S&P 500 Index ETF", Decimal("138.20"), None),
}
OPENING_UNITS = {"XEQT": Decimal("60"), "VFV": Decimal("4")}
OPENING_TFSA_CASH = Decimal("12.40")
# Month-on-month price moves, repeated.
DRIFTS = [
    Decimal(text)
    for text in (
        "1.021",
        "0.994",
        "1.013",
        "1.008",
        "0.987",
        "1.026",
        "1.004",
        "1.017",
        "0.996",
        "1.011",
        "1.009",
        "0.992",
    )
]

COOP_PAY = Decimal("2180.42")
TA_PAY = Decimal("618.40")
RENT = {"coop": Decimal("1250.00"), "school": Decimal("780.00")}
PHONE = Decimal("45.00")
TFSA_CONTRIBUTION = Decimal("500.00")
TO_SAVINGS = Decimal("750.00")
FROM_SAVINGS = Decimal("600.00")
TUITION = Decimal("6950.00")
OSAP = Decimal("4600.00")
SAVINGS_RATE = Decimal("0.0225")


def add_months(day, months):
    """The first of the month `months` after `day`'s month."""
    years, month = divmod(day.month - 1 + months, 12)
    return date(day.year + years, month + 1, 1)


def term_start(day):
    """The first day of the four-month term holding `day` (January, May or September)."""
    return date(day.year, (day.month - 1) // 4 * 4 + 1, 1)


def month_end(day):
    return add_months(day, 1) - timedelta(days=1)


def cents(rng, low, high):
    """A random amount between `low` and `high` (strings), to the cent."""
    return Decimal(rng.randint(int(Decimal(low) * 100), int(Decimal(high) * 100))) / 100


@dataclass(frozen=True)
class Term:
    kind: str  # coop or school
    name: str
    start: date
    end: date

    def holds(self, day):
        return self.start <= day <= self.end


@dataclass(frozen=True)
class Row:
    account: str
    day: date
    description: str  # as the bank prints it
    amount: Decimal  # negative is money out (a purchase, on the card)
    category: str | None = None  # what Alex files it under; None leaves it to the app
    code: str = ""  # Wealthsimple's transaction type
    label: str = ""  # Alex labels this e-transfer's person (who stays in the bank text only)
    balance: Decimal = Decimal("0")  # the account's balance after the row (cash, for the TFSA)

    @property
    def skipped(self):
        """Trades: the import skips them (Wealthsimple statements)."""
        return self.code in ("BUY", "SELL")


@dataclass(frozen=True)
class Trip:
    name: str
    start: date
    end: date


@dataclass
class Statement:
    account: AccountSpec
    first: date
    last: date
    rows: list = field(default_factory=list)
    today: date = None
    # The current month's file of a sample account: written for the import video, and a PDF
    # for the accounts in PDF_SAMPLES.
    sample: bool = False

    @property
    def imported_rows(self):
        """The rows the import reads, in file order (an ImportRow's position)."""
        return [row for row in self.rows if not row.skipped]

    @property
    def pdf(self):
        return self.sample and self.account.key in PDF_SAMPLES

    @property
    def filename(self):
        return f"{self.account.slug}-{self.last:%Y-%m}.{'pdf' if self.pdf else 'csv'}"

    def render(self):
        if self.pdf:
            return wealthsimple_pdf(self)
        return RENDERERS[self.account.format](self)


class Story:
    """Alex's money from `start` to yesterday: rows per account, TFSA holdings at each month
    end and today, and the terms, paydays and trip the plan is built from."""

    def __init__(self, today, seed=SEED):
        self.today = today
        self.last_day = today - timedelta(days=1)
        school_start = term_start(today)
        coop_start = add_months(school_start, -4)
        earlier_start = add_months(coop_start, -4)
        self.terms = [
            self._term("school", earlier_start),
            self._term("coop", coop_start),
            self._term("school", school_start),
        ]
        self.earlier, self.coop, self.school = self.terms
        self.start = add_months(coop_start, -2)
        self.rows = []
        self.balances = {spec.key: spec.opening for spec in ACCOUNTS}
        self.balances["tfsa"] = OPENING_TFSA_CASH
        self.units = dict(OPENING_UNITS)
        self.holdings = {}  # day: [holding dicts]
        self.paydays = self._paydays()
        self.trip = self._trip()
        self.rng = random.Random(seed)
        self._snapshot(self.start - timedelta(days=1))
        day = self.start
        while day <= self.last_day:
            self._day(day)
            day += timedelta(days=1)
        self._snapshot(today)

    # --- Terms and dates ---

    def _term(self, kind, start):
        season = f"{SEASONS[start.month]} {start.year}"
        name = f"{season} co-op: {EMPLOYER}" if kind == "coop" else f"{season} school term"
        return Term(kind, name, start, add_months(start, 4) - timedelta(days=1))

    def term_on(self, day):
        return next(term for term in self.terms if term.holds(day))

    def _paydays(self):
        """Every second Friday of the co-op term, the first after about two weeks of work."""
        day = self.coop.start + timedelta(days=11)
        day += timedelta(days=(4 - day.weekday()) % 7)
        days = []
        while day <= self.coop.end:
            days.append(day)
            day += timedelta(days=14)
        return days

    def _trip(self):
        """Reading week in New York when it's behind us, else a long weekend during co-op."""
        reading = self.school.start + timedelta(days=45)
        if reading + timedelta(days=4) < self.last_day:
            return Trip("New York reading week", reading, reading + timedelta(days=3))
        start = self.coop.start + timedelta(days=60)
        return Trip("New York long weekend", start, start + timedelta(days=3))

    @property
    def osap_day(self):
        return self.school.start + timedelta(days=2)

    @property
    def tuition_day(self):
        return self.school.start + timedelta(days=5)

    def ta_days(self, term):
        """The TA job pays on the 25th of each month of a school term."""
        return [
            date(month.year, month.month, 25)
            for month in (add_months(term.start, n) for n in range(4))
        ]

    def months(self):
        """The first day of every month from the start to today's."""
        month, months = self.start, []
        while month <= self.today:
            months.append(month)
            month = add_months(month, 1)
        return months

    def price(self, ticker, day):
        price = SECURITIES[ticker][1]
        month = self.start
        index = 0
        while month <= day:
            price *= DRIFTS[index % len(DRIFTS)]
            month = add_months(month, 1)
            index += 1
        return price.quantize(CENT, ROUND_HALF_UP)

    # --- Rows ---

    def add(self, account, day, description, amount, category=None, **extra):
        self.balances[account] += amount
        self.rows.append(
            Row(
                account, day, description, amount, category, balance=self.balances[account], **extra
            )
        )

    def _day(self, day):
        rng = self.rng
        term = self.term_on(day)
        coop = term.kind == "coop"
        city = "TORONTO ON" if coop else "WATERLOO ON"

        # Chequing: rent, phone, pay, savings, the card payment, tuition.
        if day.day == 1:
            if coop:
                self.add(
                    "chequing",
                    day,
                    "[CW] INTERAC E-TRANSFER SENT MAPLEVIEW PROPERTY MGMT",
                    -RENT["coop"],
                    "Rent",
                    label="Rent",
                )
            else:
                self.add(
                    "chequing",
                    day,
                    "[PR]BILL PAYMENT NORTHDALE STUDENT RENTALS",
                    -RENT["school"],
                    "Rent",
                )
        if day.day == 3:
            self.add("chequing", day, "[PR]BILL PAYMENT FREEDOM MOBILE", -PHONE)
        if day in self.paydays:
            self.add("chequing", day, f"[DS]PAYROLL DEPOSIT {EMPLOYER.upper()}", COOP_PAY, "Pay")
        if not coop and day.day == 25:
            self.add("chequing", day, "[DS]PAYROLL DEPOSIT UWATERLOO", TA_PAY, "Pay")
        if coop and day.day == 2:
            self.add("chequing", day, "[CW] WEALTHSIMPLE INVESTMENTS", -TFSA_CONTRIBUTION)
            self.add(
                "tfsa",
                day,
                f"Contribution (executed at {day.isoformat()})",
                TFSA_CONTRIBUTION,
                code="CONT",
            )
        if coop and day.day == 3:
            self._buy(day)
        if day.day == 16:
            if coop:
                self.add("chequing", day, "[CW] WEALTHSIMPLE CASH TRANSFER", -TO_SAVINGS)
                self.add("cash", day, "Transfer in from chequing", TO_SAVINGS, code="TRFIN")
            else:
                self.add("cash", day, "Transfer out to chequing", -FROM_SAVINGS, code="TRFOUT")
                self.add("chequing", day, "[DS]WEALTHSIMPLE CASH TRANSFER", FROM_SAVINGS)
        if day.day == 22:
            owed = -sum(
                (
                    row.amount
                    for row in self.rows
                    if row.account == "visa"
                    and row.amount < 0
                    and row.day < day.replace(day=1)
                    and row.day >= add_months(day, -1)
                ),
                Decimal("0"),
            )
            if owed > 0:
                self.add("chequing", day, "[PR]BILL PAYMENT CIBC VISA", -owed)
                self.add("visa", day, "PAYMENT THANK YOU/PAIEMENT MERCI", owed)
        if day == self.osap_day:
            self.add("chequing", day, "[DS]OSAP DISBURSEMENT", OSAP, "Other income")
        if day == self.tuition_day:
            self.add("chequing", day, "[PR]BILL PAYMENT UWATERLOO TUITION", -TUITION, "Education")
        if rng.random() < 0.03:
            self.add(
                "chequing",
                day,
                "[CW] INTERAC E-TRANSFER SENT SAM EXAMPLE",
                -cents(rng, "15", "45"),
            )
        if rng.random() < 0.025:
            self.add(
                "chequing",
                day,
                "[DS]INTERAC ETRNSFR RECEIVED RILEY SAMPLE",
                cents(rng, "12", "40"),
            )

        # The card: everyday spending.
        if rng.random() < 0.45:
            if rng.random() < (0.35 if coop else 0.15):
                self.add(
                    "visa", day, f"STARBUCKS #418 {city}", -cents(rng, "5.25", "7.95"), "Coffee"
                )
            else:
                self.add(
                    "visa", day, f"TIM HORTONS #827 {city}", -cents(rng, "2.35", "5.80"), "Coffee"
                )
        if day.weekday() == 5 or rng.random() < 0.08:
            stores = (
                ("FARM BOY #27", "NO FRILLS #352", "T&T SUPERMARKET #014")
                if coop
                else ("ZEHRS #528", "FOOD BASICS #690", "T&T SUPERMARKET #034")
            )
            self.add("visa", day, f"{rng.choice(stores)} {city}", -cents(rng, "22", "74"))
        if rng.random() < 0.15:
            places = (
                ("PAI NORTHERN THAI", "SQ *BANH MI BOYS", "SUSHI MAKI BAR")
                if coop
                else ("LAZEEZ SHAWARMA", "SQ *MR PANCHO", "CAMPUS PIZZA")
            )
            self.add("visa", day, f"{rng.choice(places)} {city}", -cents(rng, "12", "38"), "Dining")
        if coop and day.weekday() == 0:
            self.add("visa", day, "PRESTO AUTOLOAD TORONTO ON", -Decimal("40.00"))
        if not coop and day.weekday() == 5 and rng.random() < 0.15:
            self.add("visa", day, "GO TRANSIT KITCHENER ON", -Decimal("18.40"))
        if rng.random() < 0.05:
            shop = rng.choice(
                (
                    "AMAZON.CA MARKETPLACE",
                    f"UNIQLO {city}",
                    f"CANADIAN TIRE #224 {city}",
                    f"INDIGO #251 {city}",
                )
            )
            self.add("visa", day, shop, -cents(rng, "14", "89"), "Shopping")
        if rng.random() < 0.035:
            if rng.random() < 0.5:
                self.add("visa", day, f"CINEPLEX {city}", -cents(rng, "13", "31"))
            else:
                self.add("visa", day, "STEAM PURCHASE", -cents(rng, "9", "45"))
        if rng.random() < 0.025:
            self.add("visa", day, f"SHOPPERS DRUG MART #106 {city}", -cents(rng, "8", "42"))
        if day.day == 12:
            self.add("visa", day, f"SQ *FADE STUDIO {city}", -Decimal("32.00"), "Personal care")
        if day.day == 8:
            self.add("visa", day, "SPOTIFY", -Decimal("11.99"))
        if day.day == 15:
            self.add("visa", day, "NETFLIX.COM", -Decimal("18.99"))
        if day == self.school.start + timedelta(days=3):
            self.add("visa", day, "UW BOOKSTORE WATERLOO ON", -Decimal("214.37"), "Education")

        # The trip: a flight on the card, US dollars for the city.
        if day == self.trip.start - timedelta(days=30):
            self.add("visa", day, "PORTER AIRLINES TORONTO ON", -Decimal("286.40"))
        if day == self.trip.start - timedelta(days=5):
            self.add(
                "chequing", day, "[CW] TRANSFER TO USD ACCOUNT", -Decimal("410.00"), "Transfer"
            )
            self.add("usd", day, "[DS]TRANSFER FROM CAD ACCOUNT", Decimal("300.00"), "Transfer")
        if self.trip.start <= day <= self.trip.end:
            self.add("usd", day, "[DN]MTA NYCT PAYGO", -Decimal("5.80"), "Transit")
            place, low, high, category = (
                ("JOES PIZZA", "8", "19", "Dining"),
                ("STRAND BOOK STORE", "18", "36", "Shopping"),
                ("KATZS DELICATESSEN", "28", "44", "Dining"),
                ("DUANE READE", "6", "15", "Health"),
            )[(day - self.trip.start).days]
            self.add("usd", day, f"[DN]{place}", -cents(rng, low, high), category)

        # Wealthsimple Cash: a few card purchases and the month's interest.
        if rng.random() < 0.04:
            if rng.random() < 0.5:
                self.add("cash", day, "Uber Eats", -cents(rng, "18", "34"), "Dining", code="SPEND")
            else:
                self.add("cash", day, "Lyft", -cents(rng, "9", "21"), "Transit", code="SPEND")
        if day == month_end(day):
            interest = (self.balances["cash"] * SAVINGS_RATE / 12).quantize(CENT, ROUND_HALF_UP)
            if interest > 0:
                self.add("cash", day, "Interest earned", interest, code="INT")
            self._snapshot(day)

        # The TFSA's quarterly dividend.
        if day.month in (3, 6, 9, 12) and day.day == 27:
            name, _, per_unit = SECURITIES["XEQT"]
            amount = (self.units["XEQT"] * per_unit).quantize(CENT, ROUND_HALF_UP)
            self.add("tfsa", day, f"XEQT - {name}: Cash dividend distribution", amount, code="DIV")

    def _buy(self, day):
        """Invests the TFSA's cash: about 70% XEQT, the rest VFV, whole units."""
        for ticker, share in (("XEQT", Decimal("0.7")), ("VFV", Decimal("1"))):
            price = self.price(ticker, day)
            units = (self.balances["tfsa"] * share // price).quantize(Decimal("1"))
            if units <= 0:
                continue
            cost = units * price
            name = SECURITIES[ticker][0]
            self.units[ticker] += units
            self.add(
                "tfsa",
                day,
                f"{ticker} - {name}: Bought {units}.0000 shares (executed at {day.isoformat()})",
                -cost,
                code="BUY",
            )

    def _snapshot(self, day):
        rows = []
        for ticker, (name, _, _) in SECURITIES.items():
            price = self.price(ticker, day)
            units = self.units[ticker]
            rows.append(
                {
                    "name": name,
                    "ticker": ticker,
                    "type": "etf",
                    "quantity": units,
                    "price": price,
                    "value": (units * price).quantize(CENT),
                    "currency": "CAD",
                }
            )
        cash = self.balances["tfsa"]
        if cash > 0:
            rows.append(
                {
                    "name": "Cash",
                    "ticker": "",
                    "type": "cash",
                    "quantity": cash,
                    "price": Decimal("1"),
                    "value": cash,
                    "currency": "CAD",
                }
            )
        self.holdings[day] = rows

    # --- Balances and files ---

    def balance(self, key, day):
        """The account's balance at the end of `day`: the amount owed for the card, the
        holdings' value for the TFSA (on a snapshot day)."""
        if key == "tfsa":
            return sum((row["value"] for row in self.holdings[day]), Decimal("0"))
        spec = ACCOUNT[key]
        total = spec.opening + sum(
            (row.amount for row in self.rows if row.account == key and row.day <= day),
            Decimal("0"),
        )
        return -total if spec.type == "credit_card" else total

    def balance_days(self):
        """The day before the history starts, each month end in it, and today."""
        return sorted(self.holdings)

    def statements(self, month):
        """The month's statement per account that has rows in it. The current month's runs
        from a few days before the 1st to yesterday, overlapping last month's."""
        first = month
        last = min(month_end(month), self.last_day)
        current = month == self.today.replace(day=1)
        if current:
            first = max(self.start, month - timedelta(days=OVERLAP_DAYS))
        found = []
        for spec in ACCOUNTS:
            rows = [
                row for row in self.rows if row.account == spec.key and first <= row.day <= last
            ]
            if any(not row.skipped for row in rows):
                sample = current and spec.key in SAMPLE_ACCOUNTS
                found.append(Statement(spec, first, last, rows, self.today, sample))
        return found

    def by_account(self):
        rows = defaultdict(list)
        for row in self.rows:
            rows[row.account].append(row)
        return rows


# --- File formats ---


def _csv(lines):
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    for line in lines:
        writer.writerow(line)
    return out.getvalue().encode("utf-8")


def _amount(value):
    return f"{value:.2f}"


def bmo_bank(statement):
    """BMO's chequing export: a "valid as of" line, blank lines, the header and the rows, with
    the card number masked."""
    header = [
        [
            f"Following data is valid as of {statement.today:%Y%m%d}093000 "
            "(Year/Month/Day/Hour/Minute/Second)"
        ],
        [],
        [],
        [
            "First Bank Card",
            "Transaction Type",
            "Date Posted",
            " Transaction Amount",
            "Description",
        ],
        [],
        [],
    ]
    rows = [
        [
            "'XXXXXXXXXXXXXXXX'",
            "DEBIT" if row.amount < 0 else "CREDIT",
            f"{row.day:%Y%m%d}",
            _amount(row.amount),
            row.description,
        ]
        for row in statement.rows
    ]
    return _csv(header + rows)


def cibc_card(statement):
    """CIBC's card export: no header; date, description, debit, credit, masked card number."""
    return _csv(
        [
            row.day.isoformat(),
            row.description,
            _amount(-row.amount) if row.amount < 0 else "",
            _amount(row.amount) if row.amount > 0 else "",
            "XXXX********XXXX",
        ]
        for row in statement.rows
    )


def wealthsimple_cash(statement):
    return _csv(
        [["date", "transaction", "description", "amount", "balance"]]
        + [
            [
                row.day.isoformat(),
                row.code,
                row.description,
                _amount(row.amount),
                _amount(row.balance),
            ]
            for row in statement.rows
        ]
    )


def wealthsimple_investment(statement):
    return _csv(
        [["date", "transaction", "description", "amount", "balance", "currency"]]
        + [
            [
                row.day.isoformat(),
                row.code,
                row.description,
                _amount(row.amount),
                _amount(row.balance),
                "CAD",
            ]
            for row in statement.rows
        ]
    )


RENDERERS = {
    BMO_BANK: bmo_bank,
    CIBC_CARD: cibc_card,
    WEALTHSIMPLE_CASH: wealthsimple_cash,
    WEALTHSIMPLE_INVESTMENT: wealthsimple_investment,
}

PDF_ROWS_PER_PAGE = 36


def _pdf_money(value):
    text = f"${abs(value):,.2f}"
    return f"–{text}" if value < 0 else text


def wealthsimple_pdf(statement):
    """Wealthsimple's PDF statement (DATE, POSTED DATE, DESCRIPTION, AMOUNT (CAD), BALANCE
    (CAD), ISO dates, money out as "–$9.99"), drawn with reportlab, a dev dependency."""
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter)
    width, height = letter
    size = 8
    rows = statement.rows
    pages = [rows[at : at + PDF_ROWS_PER_PAGE] for at in range(0, len(rows), PDF_ROWS_PER_PAGE)]
    period = (
        f"{statement.first:%b} {statement.first.day} - {statement.last:%b} "
        f"{statement.last.day}, {statement.last.year}"
    )

    def text(x, y, value, bold=False):
        pdf.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        if x < 0:
            x = -x - pdf.stringWidth(value, "Helvetica-Bold" if bold else "Helvetica", size)
        pdf.drawString(x, y, value)

    for number, page in enumerate(pages, start=1):
        y = height - 50
        if number == 1:
            text(40, y, "Wealthsimple", bold=True)
            text(380, y, "Cash account statement")
            y -= 14
            text(40, y, "Alex Demo")
            text(380, y, period)
            y -= 28
            text(40, y, "Activity", bold=True)
            y -= 14
        else:
            text(40, y, f"Page {number} of {len(pages)}")
            y -= 28
        for x, label in (
            (40, "DATE"),
            (110, "POSTED DATE"),
            (190, "DESCRIPTION"),
            (-470, "AMOUNT (CAD)"),
            (-560, "BALANCE (CAD)"),
        ):
            text(x, y, label, bold=True)
        y -= 14
        for row in page:
            text(40, y, row.day.isoformat())
            text(110, y, row.day.isoformat())
            text(190, y, row.description)
            text(-470, y, _pdf_money(row.amount))
            text(-560, y, _pdf_money(row.balance))
            y -= 14
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()
