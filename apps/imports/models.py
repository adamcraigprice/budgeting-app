import json

from django.core.exceptions import ValidationError
from django.db import models
from django.urls import reverse
from django.utils import timezone

from apps.banking.models import Account, BalanceSnapshot, InvestmentType, quantity_field
from apps.core import dates
from apps.core.fields import BlindIndexField, EncryptedTextField
from apps.core.models import OwnedModel
from apps.core.money import currency_field, money_field
from apps.core.validators import no_account_numbers
from apps.transactions.models import Category, CategorySource, Transaction, merchant_key
from apps.transactions.rules import LOW_CONFIDENCE

from .cleaning import PERSON_TRANSFER_MERCHANTS
from .parsers.mapped import DATE_FORMATS


class Parser(models.TextChoices):
    BMO_BANK = "bmo_bank", "BMO bank account CSV"
    BMO_CREDIT_CARD = "bmo_credit_card", "BMO credit card CSV"
    CIBC_BANK = "cibc_bank", "CIBC bank account CSV"
    CIBC_CREDIT_CARD = "cibc_credit_card", "CIBC credit card CSV"
    WEALTHSIMPLE_CASH = "wealthsimple_cash", "Wealthsimple Cash CSV"
    WEALTHSIMPLE_INVESTMENT = "wealthsimple_investment", "Wealthsimple investment activity CSV"
    BMO_PDF = "bmo_pdf", "BMO PDF statement"
    CIBC_PDF = "cibc_pdf", "CIBC PDF statement"
    WEALTHSIMPLE_PDF = "wealthsimple_pdf", "Wealthsimple PDF statement"
    PDF_STATEMENT = "pdf_statement", "PDF statement"
    OFX = "ofx", "OFX, QFX or QBO file"
    COLUMN_MAPPING = "column_mapping", "Read with your column mapping"
    # Brokerage activity exports (BatchKind.INVESTMENT_ACTIVITY), Milestone 12.
    WEALTHSIMPLE_ACTIVITY = "wealthsimple_activity", "Wealthsimple activity export"
    QTRADE_ACTIVITY = "qtrade_activity", "Qtrade activity export"
    DISNAT_ACTIVITY = "disnat_activity", "Disnat activity export"


class BatchStatus(models.TextChoices):
    PARSED = "parsed", "Waiting for review"
    COMMITTED = "committed", "Imported"
    UNDONE = "undone", "Undone"
    DISCARDED = "discarded", "Discarded"


class BatchKind(models.TextChoices):
    TRANSACTIONS = "transactions", "Bank or card transactions"
    INVESTMENT_ACTIVITY = "activity", "Brokerage activity"


class AmountStyle(models.TextChoices):
    NEGATIVE_OUT = "negative_out", "One amount column, money out is negative"
    POSITIVE_OUT = "positive_out", "One amount column, money out is positive"
    DEBIT_CREDIT = "debit_credit", "Separate money out and money in columns"


class ColumnMapping(OwnedModel):
    """Which column is which in a CSV or PDF statement layout no built-in parser knows, so later
    files in that layout import without asking again. Columns are 0-based indexes. A file with a
    header row is matched by `header_hash`; one without is matched by its first line's shape, and
    the user names its columns."""

    has_header = models.BooleanField(default=True)
    # Blind index of the normalised header row; empty when the file has none.
    header_hash = BlindIndexField(blank=True)
    # JSON list of column names: the file's header (identifiers stripped) or the user's names.
    column_names = EncryptedTextField()
    column_count = models.PositiveSmallIntegerField()
    date_column = models.PositiveSmallIntegerField()
    date_format = models.CharField(max_length=20, choices=DATE_FORMATS)
    description_column = models.PositiveSmallIntegerField()
    amount_style = models.CharField(max_length=20, choices=AmountStyle.choices)
    amount_column = models.PositiveSmallIntegerField(null=True, blank=True)
    debit_column = models.PositiveSmallIntegerField(null=True, blank=True)
    credit_column = models.PositiveSmallIntegerField(null=True, blank=True)
    currency_column = models.PositiveSmallIntegerField(null=True, blank=True)
    # The running balance after each row: proves the amounts and gives the closing balance.
    balance_column = models.PositiveSmallIntegerField(null=True, blank=True)

    COLUMN_FIELDS = (
        "date_column",
        "description_column",
        "amount_column",
        "debit_column",
        "credit_column",
        "currency_column",
        "balance_column",
    )

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "header_hash"],
                condition=models.Q(has_header=True),
                name="unique_column_mapping_per_header",
            )
        ]

    def __str__(self):
        return ", ".join(self.names)

    def get_absolute_url(self):
        return reverse("column_mapping_update", kwargs={"pk": self.pk})

    @property
    def names(self):
        return json.loads(self.column_names) if self.column_names else []

    @names.setter
    def names(self, names):
        self.column_names = json.dumps(list(names))

    def column_name(self, index):
        return self.names[index] if index is not None and index < len(self.names) else ""

    @property
    def column_name_of_date(self):
        return self.column_name(self.date_column)

    @property
    def column_name_of_description(self):
        return self.column_name(self.description_column)

    @property
    def amount_summary(self):
        if self.amount_style == AmountStyle.DEBIT_CREDIT:
            return (
                f"Out: {self.column_name(self.debit_column)}, "
                f"in: {self.column_name(self.credit_column)}"
            )
        sign = "negative" if self.amount_style == AmountStyle.NEGATIVE_OUT else "positive"
        return f"{self.column_name(self.amount_column)} (money out is {sign})"

    def clean(self):
        errors = {}
        names = self.names
        if len(names) != self.column_count:
            errors["column_names"] = "Name every column."
        for name in names:
            try:
                no_account_numbers(name)
            except ValidationError as error:
                errors["column_names"] = error
        if self.has_header != bool(self.header_hash):
            errors["header_hash"] = "Only a file with a header row is matched by its header."
        if self.amount_style == AmountStyle.DEBIT_CREDIT:
            required, unused = ["debit_column", "credit_column"], ["amount_column"]
        else:
            required, unused = ["amount_column"], ["debit_column", "credit_column"]
        for name in required:
            if getattr(self, name) is None:
                errors[name] = "Pick a column."
        for name in unused:
            setattr(self, name, None)
        used = {}
        for name in self.COLUMN_FIELDS:
            index = getattr(self, name)
            if index is None:
                continue
            if self.column_count is not None and index >= self.column_count:
                errors[name] = "Pick one of the file's columns."
            elif index in used:
                errors[name] = "Each column can only be used once."
            used[index] = name
        if errors:
            raise ValidationError(errors)


class ImportGroup(OwnedModel):
    """Statement files uploaded together and reviewed on one page, each its own batch."""

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Import of {timezone.localtime(self.created_at):%Y-%m-%d %H:%M}"

    def get_absolute_url(self):
        return reverse("import_group", kwargs={"pk": self.pk})

    def pending_batches(self):
        return self.batches.filter(status=BatchStatus.PARSED).select_related("account", "mapping")


class ImportBatch(OwnedModel):
    """One uploaded statement file. Its rows wait for review, then become transactions (or are
    discarded); undo deletes those transactions. The file itself is never stored, only its
    SHA-256, so a re-imported file can be flagged."""

    group = models.ForeignKey(ImportGroup, on_delete=models.CASCADE, related_name="batches")
    account = models.ForeignKey(Account, on_delete=models.CASCADE, related_name="import_batches")
    parser = models.CharField(max_length=30, choices=Parser.choices)
    # The bank the file names itself, when it does (an OFX file, a PDF's letterhead).
    # The database default lets the release before this column still save a batch.
    bank_name = models.CharField(max_length=40, blank=True, default="", db_default="")
    # The last 4 digits of the file's own account number. Confirming saves them on an account that
    # has none; afterwards they stay here only if this import did that, so undo can take them back.
    # Null, not blank, when there are none: an encrypted column can't have a database default.
    last4 = EncryptedTextField("last 4 digits", null=True, blank=True)
    # Activity batches stage PendingInvestmentRows and confirm into the investment ledger.
    kind = models.CharField(
        max_length=12, choices=BatchKind.choices, default=BatchKind.TRANSACTIONS
    )
    # The column mapping a `column_mapping` batch was read with (kept if it's deleted later).
    mapping = models.ForeignKey(
        ColumnMapping,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="batches",
    )
    file_sha256 = models.CharField(max_length=64, db_index=True)
    status = models.CharField(
        max_length=10, choices=BatchStatus.choices, default=BatchStatus.PARSED
    )
    row_count = models.PositiveIntegerField(default=0)  # transaction rows found
    skipped_count = models.PositiveIntegerField(default=0)  # other lines after the header
    committed_count = models.PositiveIntegerField(default=0)  # transactions created
    first_date = models.DateField(null=True, blank=True)
    last_date = models.DateField(null=True, blank=True)
    # The last day the file covers, when it says so (coverage.py).
    covers_to = models.DateField(null=True, blank=True)
    # What the account held (or owed) at the end of the file, when the file says.
    closing_balance = money_field(null=True, blank=True)
    closing_date = models.DateField(null=True, blank=True)
    # The balance confirming this import saved, which undoing it removes.
    balance_snapshot = models.ForeignKey(
        BalanceSnapshot, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    # The account was opened for this file on the upload page, so it goes when nothing else is
    # left in it (services.account_to_close).
    opened_account = models.BooleanField(default=False, db_default=False)
    committed_at = models.DateTimeField(null=True, blank=True)
    undone_at = models.DateTimeField(null=True, blank=True)

    # For the review: the import that put this file into another account (imported_elsewhere).
    elsewhere = None

    class Meta:
        ordering = ["-created_at"]
        verbose_name_plural = "import batches"

    def __str__(self):
        return f"{self.get_parser_display()} · {self.period}"

    @property
    def period(self):
        """The dates its rows cover: "Dec 1 to Dec 22, 2026"."""
        return dates.span(self.first_date, self.last_date) if self.last_date else "no dates"

    @property
    def kept_balance(self):
        """The balance this import left on its closing day that undoing it doesn't take away: the
        day already had one, which isn't kept anywhere (balances.save). None for any other."""
        if self.closing_date is None or self.balance_snapshot_id:
            return None
        return BalanceSnapshot.objects.filter(
            account=self.account_id, date=self.closing_date, balance=self.closing_balance
        ).first()

    @property
    def crosses_years(self):
        """Its rows need their year to be told apart."""
        return bool(self.last_date) and self.first_date.year != self.last_date.year

    def clean(self):
        if self.account_id and self.account.user_id != self.user_id:
            raise ValidationError({"account": "Pick one of your own accounts."})
        if self.group_id and self.group.user_id != self.user_id:
            raise ValidationError({"group": "Add files to your own imports only."})
        if self.mapping_id and self.mapping.user_id != self.user_id:
            raise ValidationError({"mapping": "Use your own column mappings only."})

    @property
    def bank(self):
        from .parsers import bank_for

        return self.bank_name or bank_for(self.parser)

    def bank_differs_from_account(self):
        """True when the account names an institution and this file's bank isn't it."""
        institution = self.account.institution_name.casefold()
        return bool(institution) and self.bank.casefold() not in institution

    def get_absolute_url(self):
        return reverse("import_detail", kwargs={"pk": self.pk})

    def earlier_imports_of_same_file(self):
        """Other pending or imported batches of this exact file, in any account."""
        return (
            ImportBatch.objects.filter(user=self.user_id, file_sha256=self.file_sha256)
            .filter(status__in=[BatchStatus.PARSED, BatchStatus.COMMITTED])
            .exclude(pk=self.pk)
            .select_related("account")
        )

    def imported_elsewhere(self, earlier):
        """The one of `earlier` (earlier_imports_of_same_file) that put this very file into
        another account, or None: adding it here too would count the same money twice."""
        for each in earlier:
            if each.status == BatchStatus.COMMITTED and each.account_id != self.account_id:
                return each
        return None


class ImportRow(OwnedModel):
    """A parsed row waiting for review. Rows are deleted when the batch is confirmed or
    discarded, which purges their raw text (stale ones go after 7 days, from the daily cron).

    Import intelligence fills the rest when the file is read: a duplicate of a transaction (or
    of a row in another file waiting for review) in the same account starts unticked, and a
    likely other half of a transfer, in another account, starts in the transfer category."""

    batch = models.ForeignKey(ImportBatch, on_delete=models.CASCADE, related_name="rows")
    position = models.PositiveIntegerField()  # order in the file
    date = models.DateField()
    amount = money_field()
    # The bank's text with identifiers already stripped.
    raw_description = EncryptedTextField(blank=True)
    description_hash = BlindIndexField(blank=True)
    merchant_name = models.CharField(max_length=100, validators=[no_account_numbers])
    # Suggested by the user's merchant rules or the built-in ones; the review can change it.
    category = models.ForeignKey(
        Category, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    category_source = models.CharField(max_length=10, choices=CategorySource.choices, blank=True)
    confidence = models.DecimalField(max_digits=3, decimal_places=2, null=True, blank=True)
    duplicate_of = models.ForeignKey(
        Transaction, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    duplicate_of_row = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    # The other half of a likely transfer: a saved transaction, or a row in another file of
    # this review (both rows point at each other).
    transfer_match = models.ForeignKey(
        Transaction, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    transfer_match_row = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    # AI suggestions (apps/ai/suggestions.py): `ai_checked` is set once the AI has looked at
    # the row, whatever it answered. The review starts on `ai_category` and offers
    # `ai_merchant_name` ticked; both apply only if the review keeps them (confirm_batch).
    ai_checked = models.BooleanField(default=False)
    ai_category = models.ForeignKey(
        Category, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    ai_merchant_name = models.CharField(max_length=100, blank=True)

    class Meta:
        ordering = ["batch", "position"]

    def __str__(self):
        return f"{self.date} {self.merchant_name} {self.amount}"

    @property
    def is_duplicate(self):
        return bool(self.duplicate_of_id or self.duplicate_of_row_id)

    @property
    def has_transfer_match(self):
        return bool(self.transfer_match_id or self.transfer_match_row_id)

    @property
    def is_low_confidence(self):
        return self.confidence is not None and self.confidence < LOW_CONFIDENCE

    @property
    def follows(self):
        """Rows that say the same here take the category picked for one of them on the review
        (static/js/imports.js). Empty for a matched transfer, and for a transfer between people:
        its merchant doesn't say who, so two of them can be anything."""
        if self.has_transfer_match or self.merchant_name in PERSON_TRANSFER_MERCHANTS:
            return ""
        return merchant_key(self.merchant_name)


class PendingInvestmentRow(OwnedModel):
    """A parsed row of a brokerage activity file waiting for review (an activity batch). Rows
    are deleted when the batch is confirmed or discarded, which purges their raw text (stale
    ones go after 7 days, from the daily cron). Amounts follow `InvestmentTransaction`: the
    cash effect on the account, negative is cash out (a buy)."""

    batch = models.ForeignKey(ImportBatch, on_delete=models.CASCADE, related_name="investment_rows")
    position = models.PositiveIntegerField()  # order in the file
    date = models.DateField()
    settlement_date = models.DateField(null=True, blank=True)
    type = models.CharField(max_length=10, choices=InvestmentType.choices)
    # The finer label: dividend, interest, contribution, deposit, withdrawal, tax, split, ...
    subtype = models.CharField(max_length=40, blank=True)
    # The brokerage's symbol and security name, identifiers stripped.
    symbol = models.CharField(max_length=30, blank=True, validators=[no_account_numbers])
    name = models.CharField(max_length=200, blank=True, validators=[no_account_numbers])
    quantity = quantity_field(default=0)
    price = quantity_field(null=True, blank=True)
    amount = money_field()
    fees = money_field(default=0)
    currency = currency_field()
    # The row's description with identifiers stripped.
    description = EncryptedTextField(blank=True)
    # `import:<sha256>` (activity.fingerprint): the key the row is saved under.
    fingerprint = models.CharField(max_length=80)
    # Already in the account's ledger, or repeated earlier in this file: starts unticked.
    is_duplicate = models.BooleanField(default=False)
    is_contribution = models.BooleanField(default=False)

    class Meta:
        ordering = ["batch", "position"]

    def __str__(self):
        return f"{self.date} {self.type} {self.symbol} {self.amount} {self.currency}"

    def clean(self):
        if self.batch_id and self.batch.user_id != self.user_id:
            raise ValidationError("A pending row belongs to its import's owner.")

    @property
    def is_withdrawal(self):
        """Cash taken out of a registered account, flagged on the review like contributions."""
        from .activity import is_withdrawal

        return is_withdrawal(self.batch.account, self)
