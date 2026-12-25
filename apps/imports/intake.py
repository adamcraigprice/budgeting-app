"""Reading a dropped statement before anything is saved: what the file is, which account it
belongs to and why, and how its rows read. The upload page shows this per file, so the user
confirms a pairing instead of filling in a form.

Nothing here writes. The file is parsed in memory and forgotten; the upload that follows sends
it again. Matching is plain rules over the user's own accounts, in the order the evidence is
worth: the last 4 digits, transactions already there, earlier files like it, then the only
account it could be. When two accounts are equally likely it says so and picks neither; when one is
only likelier it picks that one and asks the user to check (`Match.sure`)."""

from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal

from apps.banking.models import INVESTMENT_GROUPS, Account, AccountType
from apps.core.money import Currency
from apps.transactions.models import Transaction

from . import cleaning, parsers
from .models import BatchKind, BatchStatus, ColumnMapping, ImportBatch, Parser
from .parsers.details import Details, bank_named
from .parsers.mapped import MappedLayout, Preview, number_column

PREVIEW_ROWS = 5
# Rows an account must already hold to be recognised by them (one can be a coincidence).
OVERLAP_ROWS = 2
CHECK = "Check it's the right one"
# What a mapping says about its columns, besides their names.
ANSWERS = ("date_format", "amount_style", *ColumnMapping.COLUMN_FIELDS)


@dataclass
class Match:
    """The account a file most likely belongs to. `sure` is False when it's only the best guess
    and the page should ask the user to look. Without an account, `reason` says why not, and
    `new` is True when none could be it, so the page starts on a new account."""

    account: Account | None = None
    reason: str = ""
    sure: bool = False
    new: bool = False


@dataclass
class NewAccount:
    """What the file says a new account for it would be."""

    name: str
    type: str
    currency: str
    institution_name: str


@dataclass
class Inspection:
    label: str  # "BMO credit card CSV"
    kind: str = BatchKind.TRANSACTIONS
    rows: list = field(default_factory=list)
    details: Details = field(default_factory=Details)
    match: Match = field(default_factory=Match)
    new_account: NewAccount | None = None
    # For a layout nobody has mapped yet: the guessed columns, and whether the file's own
    # running balance proves them.
    preview: Preview | None = None
    guess: dict | None = None
    proven: bool = False
    already: int = 0  # rows the matched account already has
    copied: bool = False  # pasted from a page

    @property
    def needs_mapping(self):
        return self.preview is not None

    @property
    def first_date(self):
        return min((row.date for row in self.rows), default=None)

    @property
    def last_date(self):
        return max((row.date for row in self.rows), default=None)

    @property
    def money_in(self):
        return sum((row.amount for row in self.rows if row.amount > 0), Decimal(0))

    @property
    def money_out(self):
        return -sum((row.amount for row in self.rows if row.amount < 0), Decimal(0))

    def examples(self):
        """(date, merchant, amount) for the first rows, cleaned the way an import cleans them.
        Pasted rows show their last one too: no balance comes before the oldest one, so its sign
        is the one that's only a guess (parsers.pasted)."""
        rows = self.rows[:PREVIEW_ROWS]
        if self.copied and len(self.rows) > PREVIEW_ROWS:
            rows[-1] = self.rows[-1]
        return [
            (row.date, cleaning.clean_merchant(row.description, row.amount), row.amount)
            for row in rows
        ]


def inspect(user, data, mapping=None, copied=False):
    """The file's Inspection. `mapping` (MappingForm values) reads it with those columns instead
    of the guessed ones. `copied` says it's pasted text: a saved mapping fills in its answers, and
    how it reads is still shown. Raises ValidationError for a file that can't be read at all."""
    if mapping is None and not parsers.pdf.is_pdf(data) and not parsers.ofx.is_ofx(data):
        found = parsers.activity.parse(data, parsers.MAX_ROWS)
        if found is not None:
            return _activity(user, found)
    mappings = list(ColumnMapping.objects.for_user(user))
    if mapping is None:
        try:
            result = parsers.parse(data, mappings=() if copied else mappings, copied=copied)
        except parsers.UnknownLayout as unknown:
            preview = unknown.preview
            guess, saved = preview.guess(), None
            if copied and (saved := _saved_for(preview, mappings, guess)):
                guess = {name: getattr(saved, name) for name in ANSWERS}
                if preview.style and guess["amount_column"] is not None:
                    guess["amount_style"] = preview.style  # the page's own marks say which
                if not preview.has_header:
                    preview.names = saved.names
            return _unknown(user, data, preview, guess, copied, saved)
        # A card's PDF counts purchases as positive, which only its account type says.
        if result.details.account_type == AccountType.CREDIT_CARD:
            result = parsers.parse(data, mappings=mappings, debt=True, copied=copied)
        saved = result.layout.mapping_id if result.layout.name == Parser.COLUMN_MAPPING else None
        inspection = Inspection(
            label=Parser(result.layout.name).label, rows=result.rows, details=result.details
        )
        return _matched(user, inspection, result.layout.name, saved)
    preview = parsers.preview_of(data, copied)
    # Pasted rows read again with other answers still say why they go where they go.
    saved = _saved_for(preview, mappings, mapping) if copied else None
    return _unknown(user, data, preview, mapping, copied, saved)


def _saved_for(preview, mappings, guess):
    """The saved mapping pasted text fits, or None: one that counts money out the way this page
    seems to, when there are several."""
    fit = [
        mapping
        for mapping in mappings
        if mapping.has_header == preview.has_header
        and mapping.column_count == preview.column_count
        and MappedLayout.from_mapping(mapping).fits(preview)
    ]
    alike = [mapping for mapping in fit if mapping.amount_style == guess.get("amount_style")]
    return next(iter(alike or fit), None)


def _unknown(user, data, preview, guess, copied=False, saved=None):
    """A file whose layout isn't saved yet, read with the guessed or posted columns, or pasted
    text, whose answers can come from a `saved` mapping."""
    label = "Copied rows" if copied else "New layout"
    inspection = Inspection(label=label, preview=preview, guess=guess, copied=copied)
    needed = {"date_column", "date_format", "description_column", "amount_style"}
    if needed <= {key for key, value in guess.items() if value not in (None, "")}:
        layout = MappedLayout(
            has_header=preview.has_header,
            header_hash=preview.header_hash,
            column_count=preview.column_count,
            number_column=number_column(preview.names),
            **{k: v for k, v in guess.items() if k in MappedLayout.__dataclass_fields__},
        )
        try:
            result = parsers.parse(data, layouts=[layout], copied=copied)
        except (parsers.UnknownLayout, parsers.NoRows):
            return inspection
        inspection.rows, inspection.details = result.rows, result.details
        inspection.proven = preview.proves(guess)
    return _matched(user, inspection, Parser.COLUMN_MAPPING, saved and saved.pk)


def _activity(user, found):
    """A brokerage activity export: it goes to an investment account, whatever its rows say."""
    layout = found.layout
    inspection = Inspection(
        label=Parser(layout.name).label,
        kind=BatchKind.INVESTMENT_ACTIVITY,
        rows=found.rows,
        details=Details(bank=layout.bank),
    )
    accounts = [
        account
        for account in Account.objects.for_user(user).filter(archived=False)
        if account.group in INVESTMENT_GROUPS and _bank_fits(layout.bank, account)
    ]
    earlier = _used_before(user, accounts, layout.name, None, layout.bank)
    if earlier:
        inspection.match = Match(earlier, "Your last file like this went here", sure=True)
    elif len(accounts) == 1:
        inspection.match = Match(
            accounts[0], f"Your only {layout.bank} investment account", sure=True
        )
    else:
        inspection.match = _no_match(accounts, inspection.details)
    return inspection


def _matched(user, inspection, parser, mapping_id):
    inspection.match = match_account(user, inspection.rows, inspection.details, parser, mapping_id)
    if inspection.match.account:
        inspection.already = _overlap(inspection.match.account, inspection.rows)
    inspection.new_account = new_account_for(inspection.details)
    return inspection


def match_account(user, rows, details, parser="", mapping_id=None):
    """The user's active account this file belongs to (see the module docstring), as a Match."""
    accounts = [
        account
        for account in Account.objects.for_user(user).filter(archived=False).order_by("created_at")
        if _currency_fits(details, account) and _bank_fits(details.bank, account)
    ]
    renumbered = []
    if details.last4:
        # Before the type: a PDF's is read from its words, its number isn't.
        numbers = _numbers(user, accounts)
        same = [account for account in accounts if numbers[account] == details.last4]
        same = [account for account in same if _type_fits(details, account)] or same
        if len(same) == 1:
            reason = f"The number ends in {details.last4}"
            if same[0].last4 and _type_fits(details, same[0]):
                return Match(same[0], reason, sure=True)
            return Match(same[0], f"{reason}. {CHECK}")
        # Another known number is another account, or the same card with a new number.
        renumbered = [a for a in accounts if numbers[a] and _type_fits(details, a)]
        accounts = [account for account in accounts if not numbers[account]]
    accounts = [account for account in accounts if _type_fits(details, account)]
    overlaps = {account: _overlap(account, rows) for account in accounts}
    best = max(overlaps.values(), default=0)
    if best >= OVERLAP_ROWS:
        found = [account for account, count in overlaps.items() if count == best]
        if len(found) == 1:
            # The card's own note says how many (partials/intake.html).
            return Match(found[0], "It matches transactions in this account", sure=True)
    if earlier := _used_before(user, accounts, parser, mapping_id, details.bank):
        # One bank's files look alike whichever of its accounts they're from.
        if len(accounts) > 1:
            return Match(earlier, f"Your last file like this went here. {CHECK}")
        return Match(earlier, "Your last file like this went here", sure=True)
    if len(accounts) == 1:
        account = accounts[0]
        known = bool(details.bank) and bool(account.institution_name)
        kind = account.get_type_display().lower()
        if known and details.account_type in ("", account.type):
            return Match(account, f"Your only {details.bank} {kind}", sure=True)
        return Match(account, f"The only account it fits. {CHECK}")
    if renumbered and not accounts:
        return Match(
            reason=f"Its number ends in {details.last4}, and none of yours does. Pick the account "
            "if its number changed, or open a new one"
        )
    return _no_match(accounts, details)


def _no_match(accounts, details):
    """Why no account was picked: several fit, or none does and what the file says it is."""
    if accounts:
        return Match(reason="It could be more than one of your accounts")
    kind = AccountType(details.account_type).label.lower() if details.account_type else ""
    currency = details.currency if details.currency != Currency.CAD else ""
    says = " ".join(part for part in (details.bank, currency, kind) if part)
    file = f"this {says} file" if says else "this file"
    return Match(reason=f"None of your accounts fits {file}, so it opens a new one", new=True)


def _numbers(user, accounts):
    """Each account's last 4 digits: its own, or those of a file waiting for review in it."""
    waiting = dict(
        ImportBatch.objects.for_user(user)
        .filter(status=BatchStatus.PARSED, last4__isnull=False)
        .order_by("created_at")
        .values_list("account", "last4")
    )
    return {account: account.last4 or waiting.get(account.pk, "") for account in accounts}


# Each of these is False when the file and the account say different things about the same fact.


def _currency_fits(details, account):
    return not details.currency or details.currency == account.currency


def _type_fits(details, account):
    if not details.account_type:
        return True
    if account.group in INVESTMENT_GROUPS:
        return False
    cards = {AccountType.CREDIT_CARD, AccountType.LINE_OF_CREDIT}
    if details.account_type in cards:
        return account.type in cards  # not a loan or a mortgage
    # A file that says chequing isn't a savings account's.
    return account.type in (details.account_type, AccountType.OTHER)


def _bank_fits(bank, account):
    institution = account.institution_name.casefold()
    if not bank or not institution:
        return True
    return bank_named([account.institution_name]) == bank or (bank.casefold() in institution)


def _overlap(account, rows):
    """How many of the rows' dates and amounts the account already has (each counted once)."""
    if not rows:
        return 0
    days = [row.date for row in rows]
    saved = Counter(
        Transaction.objects.filter(
            user=account.user_id, account=account, date__range=(min(days), max(days))
        ).values_list("date", "amount")
    )
    return sum((saved & Counter((row.date, row.amount) for row in rows)).values())


def _used_before(user, accounts, parser, mapping_id, bank):
    """The account the user's earlier files in this layout went to, when it's always the same."""
    batches = ImportBatch.objects.for_user(user).filter(
        parser=parser, account__in=accounts, status__in=[BatchStatus.PARSED, BatchStatus.COMMITTED]
    )
    if parser == Parser.COLUMN_MAPPING:
        if mapping_id is None:
            return None
        batches = batches.filter(mapping=mapping_id)
    elif parser in (Parser.OFX, Parser.PDF_STATEMENT):
        # Any bank's: only this bank's files are files like it.
        if not bank:
            return None
        batches = batches.filter(bank_name=bank)
    used = set(batches.values_list("account", flat=True))
    if len(used) != 1:
        return None
    return next(account for account in accounts if account.pk in used)


def new_account_for(details):
    """The account this file would open, with a name to start from."""
    type_ = details.account_type or AccountType.CHEQUING
    currency = details.currency if details.currency in Currency.values else Currency.CAD
    label = AccountType(type_).label.lower()
    return NewAccount(
        name=f"{details.bank} {label}" if details.bank else "",
        type=type_,
        currency=currency,
        institution_name=details.bank,
    )
