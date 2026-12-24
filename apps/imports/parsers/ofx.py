"""OFX files: what banks call Quicken (.qfx), QuickBooks (.qbo) or Microsoft Money (.ofx)
downloads. One documented format whichever bank it comes from, so it's the best thing to
download when a bank's Plaid connection is down: signed amounts, the account's own number (cut to
its last 4 digits here) and its closing balance all come in the file.

OFX 1.x is SGML whose value tags are never closed (`<TRNAMT>-45.67`), OFX 2.x is XML. Both are
read by one tag scanner: no XML parser, so no entities or external references to worry about.
The bank's own transaction IDs (FITID) are never kept: re-imports are caught the way every
other file's are, by date, amount and text.
"""

import html
import re
from dataclasses import dataclass, field
from datetime import datetime

from django.core.exceptions import ValidationError

from . import details
from .base import ParsedRow, parse_amount

NAME = "ofx"
LABEL = "OFX, QFX or QBO file"
TAG = re.compile(r"<(?P<end>/?)(?P<name>[A-Za-z0-9_.]++)[^<>]*+>(?P<value>[^<]*)")

ACCOUNT_TYPES = {
    "CHECKING": details.CHEQUING,
    "SAVINGS": details.SAVINGS,
    "MONEYMRKT": details.SAVINGS,
    "CREDITLINE": details.LINE_OF_CREDIT,
}


@dataclass(frozen=True)
class OFXLayout:
    """Stands in for a CSV layout in a ParseResult."""

    name: str = NAME
    bank: str = ""
    has_header: bool = True


@dataclass
class Statement:
    """One account's section of the file: its details' tags and its transactions' tags."""

    is_card: bool
    fields: dict = field(default_factory=dict)
    transactions: list[dict] = field(default_factory=list)


def is_ofx(data):
    start = data[:4096].upper()
    return b"OFXHEADER" in start or b"<OFX>" in start


def parse_date(text):
    """An OFX date: YYYYMMDD, then an optional time and zone, which are dropped."""
    try:
        return datetime.strptime(text.strip()[:8], "%Y%m%d").date()
    except ValueError:
        return None


def statements(text):
    """The file's account sections, and the bank's name from its sign-on block."""
    found, bank, current, transaction, balance = [], "", None, None, ""
    for match in TAG.finditer(text):
        name, ending = match["name"].upper(), bool(match["end"])
        value = " ".join(html.unescape(match["value"]).split())
        if name in ("STMTRS", "CCSTMTRS"):
            current = None if ending else Statement(is_card=name == "CCSTMTRS")
            if current is not None:
                found.append(current)
        elif name == "ORG" and not ending:
            bank = bank or value
        elif current is None:
            continue
        elif name == "STMTTRN":
            transaction = None if ending else {}
            if transaction is not None:
                current.transactions.append(transaction)
        elif name in ("LEDGERBAL", "AVAILBAL", "BAL"):
            balance = "" if ending else name
        elif ending or not value:
            continue
        elif transaction is not None:
            transaction.setdefault(name, value)
        elif balance:
            current.fields.setdefault(f"{balance}.{name}", value)
        else:
            current.fields.setdefault(name, value)
    return found, bank


def description(fields):
    """The payee, then the memo when it says something more (banks split long text over both,
    or repeat the payee in the memo)."""
    name = fields.get("NAME") or fields.get("PAYEE") or ""
    memo = fields.get("MEMO", "")
    if memo and memo.casefold() not in name.casefold():
        if name and memo.casefold().startswith(name.casefold()):
            return memo
        name = f"{name} {memo}".strip()
    return name or fields.get("TRNTYPE", "").title()


def parse(text, max_rows):
    """(OFXLayout, rows, skipped, Details), or a ValidationError."""
    found, org = statements(text)
    if not found:
        raise ValidationError(
            "This Quicken/OFX file has no account statement in it. Download it again, picking one "
            "account and its dates."
        )
    with_rows = [each for each in found if each.transactions]
    if len(with_rows) > 1:
        raise ValidationError(
            f"This file covers {len(with_rows)} accounts. Download one account at a time, then "
            "drop all the files here together."
        )
    statement = with_rows[0] if with_rows else found[0]
    if len(statement.transactions) > max_rows:
        raise ValidationError(
            f"This file has more than {max_rows:,} transactions. "
            "Export a shorter date range and import it in parts."
        )
    currency = statement.fields.get("CURDEF", "").upper()
    rows, skipped = [], 0
    for fields in statement.transactions:
        day = parse_date(fields.get("DTPOSTED", "")) or parse_date(fields.get("DTUSER", ""))
        amount = parse_amount(fields.get("TRNAMT", ""))
        if day is None or amount is None:
            skipped += 1
            continue
        rows.append(
            ParsedRow(date=day, amount=amount, description=description(fields), currency=currency)
        )
    if statement.is_card:
        account_type = details.CREDIT_CARD
    else:
        account_type = ACCOUNT_TYPES.get(statement.fields.get("ACCTTYPE", "").upper(), "")
    balance = parse_amount(statement.fields.get("LEDGERBAL.BALAMT", ""))
    if balance is not None and account_type in (details.CREDIT_CARD, details.LINE_OF_CREDIT):
        # Owed: most files count it as a negative holding, some as a positive amount.
        balance = abs(balance)
    bank = details.bank_named([org])
    return (
        OFXLayout(bank=bank),
        rows,
        skipped,
        details.Details(
            bank=bank,
            account_type=account_type,
            currency=currency,
            last4=details.last4(statement.fields.get("ACCTID", "")),
            balance=balance,
            balance_date=parse_date(statement.fields.get("LEDGERBAL.DTASOF", "")),
            covers_to=parse_date(statement.fields.get("DTEND", "")),
        ),
    )
