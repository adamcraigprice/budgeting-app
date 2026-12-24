"""What a statement file says about its account besides the transactions: whose it is (bank,
type, currency, the last 4 digits of its number) and what it held at the end. Used to match the
file to one of the user's accounts and to offer the closing balance on the review.

Only the last 4 digits of an account or card number ever leave this module: the number itself
is read, cut and dropped here, in memory."""

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

CHEQUING, SAVINGS, CREDIT_CARD = "chequing", "savings", "credit_card"
LINE_OF_CREDIT = "line_of_credit"

# The bank's name as statements and downloads write it -> the name the app shows.
BANKS = (
    ("BMO", re.compile(r"\bBMO\b|\bBank of Montreal\b", re.IGNORECASE)),
    ("CIBC", re.compile(r"\bCIBC\b", re.IGNORECASE)),
    ("Wealthsimple", re.compile(r"\bWealthsimple\b", re.IGNORECASE)),
    ("RBC", re.compile(r"\bRBC\b|\bRoyal Bank\b", re.IGNORECASE)),
    ("TD", re.compile(r"\bTD\b|\bToronto[- ]Dominion\b", re.IGNORECASE)),
    ("Scotiabank", re.compile(r"\bScotia(?:bank)?\b|\bBank of Nova Scotia\b", re.IGNORECASE)),
    ("Tangerine", re.compile(r"\bTangerine\b", re.IGNORECASE)),
    ("National Bank", re.compile(r"\bNational Bank\b|\bBanque Nationale\b", re.IGNORECASE)),
    ("Desjardins", re.compile(r"\bDesjardins\b", re.IGNORECASE)),
    ("Simplii", re.compile(r"\bSimplii\b", re.IGNORECASE)),
    ("EQ Bank", re.compile(r"\bEQ Bank\b|\bEquitable Bank\b", re.IGNORECASE)),
    ("American Express", re.compile(r"\bAmerican Express\b|\bAmex\b", re.IGNORECASE)),
)
# A number as a statement prints it: digits, X, * or bullets in groups split by spaces or dashes.
# Every repeat is possessive (`++`): a row of asterisks used as a line must not be tried in every
# possible split.
_NUMBER = r"[\dX*•]++(?:[ -][\dX*•]++){0,8}+"
CARD_NUMBER = re.compile(r"[\dXx*•]{12,19}")
LABELLED_NUMBER = re.compile(
    r"\b(?:card|account|acct)\b\.?+\s*+(?:number|no|num|#)?+\s*+[.:#]*+\s*+"
    rf"\x1f?+\s*+(?P<number>{_NUMBER})(?=\s*+(?:\x1f|$|[^\dX*•\s-]))",
    re.IGNORECASE,
)
MASKED_NUMBER = re.compile(
    r"(?<![X*•])(?<![X*•][ -])(?:[X*•]{2,}+[ -]?)++(?P<last>\d{4})(?!\d)", re.IGNORECASE
)
DATE_SHAPE = re.compile(r"(?:19|20)\d{2}[ -]\d{2}[ -]\d{2}")


@dataclass(frozen=True)
class Details:
    bank: str = ""
    account_type: str = ""  # an AccountType value, when the file says
    currency: str = ""
    last4: str = ""
    # As the app stores it: what the account holds, or what's owed on a debt account.
    balance: Decimal | None = None
    balance_date: date | None = None
    # The last day the file covers, when it says: later than its last transaction when nothing
    # happened after that, and not the balance's date (an old month downloaded today has today's).
    covers_to: date | None = None


def bank_named(lines):
    """The bank named most often in `lines`, the first one named when it's a tie, or ""."""
    counts, first = {}, {}
    for position, line in enumerate(lines):
        for bank, pattern in BANKS:
            if found := len(pattern.findall(line)):
                counts[bank] = counts.get(bank, 0) + found
                first.setdefault(bank, position)
    return max(counts, key=lambda bank: (counts[bank], -first[bank]), default="")


def last4(number):
    """The last 4 digits of an account or card number, or "" when it doesn't end in 4 digits
    (or is too short to be one, like a cheque number)."""
    number = re.sub(r"[\s'\"-]", "", number or "")
    return number[-4:] if len(number) >= 6 and number[-4:].isdigit() else ""


def is_card_number(text):
    """True for a card number, whole or masked however far ("XXXX********XXXX")."""
    return bool(CARD_NUMBER.fullmatch(re.sub(r"[\s-]", "", text or "")))


def printed_last4(lines):
    """The last 4 digits of the first account or card number printed in `lines` (text whose
    cells are joined by \\x1f, so two columns' digits are never read as one number)."""
    for line in lines:
        for match in LABELLED_NUMBER.finditer(line):
            if DATE_SHAPE.fullmatch(match["number"]):
                continue  # "Account 2026-10-31"
            if found := last4(match["number"]):
                return found
    for line in lines:
        if match := MASKED_NUMBER.search(line):
            return match["last"]
    return ""


@dataclass(frozen=True)
class RunningBalance:
    """One line of a file with a balance column: the balance after `amount` moved."""

    date: date
    amount: Decimal
    balance: Decimal


def closing(steps, debt=False):
    """(balance, date) after the latest of `steps` (RunningBalance, in file order), or None.
    Oldest-first and newest-first files are told apart by their dates, or by which order the
    arithmetic holds in when every line has the same date.

    On a debt account the balance is what's owed: a file that counts it as a negative holding
    (a purchase lowers it) is turned around."""
    if not steps:
        return None
    if steps[0].date < steps[-1].date:
        latest, ordered = steps[-1], steps
    elif steps[0].date > steps[-1].date:
        latest, ordered = steps[0], steps[::-1]
    elif len(steps) == 1:
        latest, ordered = steps[0], steps
    elif orientation(steps):
        latest, ordered = steps[-1], steps
    elif orientation(steps[::-1]):
        latest, ordered = steps[0], steps[::-1]
    else:
        return None
    balance = latest.balance
    if debt and orientation(ordered) >= 0:
        # Counted like a holding, or no telling: owed is the size of it.
        balance = -balance if orientation(ordered) > 0 else abs(balance)
    return balance, latest.date


def orientation(steps):
    """1 when every step's balance is the one before plus its amount, -1 when it's the one
    before minus it (what's owed on a card), 0 when neither holds (or there's nothing to
    compare). `steps` are oldest first."""
    pairs = list(zip(steps, steps[1:], strict=False))
    if not pairs:
        return 0
    if all(after.balance == before.balance + after.amount for before, after in pairs):
        return 1
    if all(after.balance == before.balance - after.amount for before, after in pairs):
        return -1
    return 0


def adds_up(steps):
    """True when the running balance proves the amounts, in either file order: at least two
    lines, and every balance follows from the one before. It can't say which way money went: a
    card's balance rises with every purchase, a chequing account's falls."""
    return bool(orientation(steps) or orientation(steps[::-1]))
