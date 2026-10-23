from django.core.exceptions import ValidationError
from django.db import models
from django.urls import reverse

from apps.banking.models import Account
from apps.core.fields import EncryptedTextField
from apps.core.models import OwnedModel
from apps.core.money import money_field
from apps.core.validators import no_account_numbers
from apps.transactions.models import Category


class Parser(models.TextChoices):
    BMO_BANK = "bmo_bank", "BMO bank account CSV"
    BMO_CREDIT_CARD = "bmo_credit_card", "BMO credit card CSV"
    CIBC_BANK = "cibc_bank", "CIBC bank account CSV"
    CIBC_CREDIT_CARD = "cibc_credit_card", "CIBC credit card CSV"
    WEALTHSIMPLE_CASH = "wealthsimple_cash", "Wealthsimple Cash CSV"
    WEALTHSIMPLE_INVESTMENT = "wealthsimple_investment", "Wealthsimple investment activity CSV"


class BatchStatus(models.TextChoices):
    PARSED = "parsed", "Waiting for review"
    COMMITTED = "committed", "Imported"
    UNDONE = "undone", "Undone"
    DISCARDED = "discarded", "Discarded"


class ImportGroup(OwnedModel):
    """Statement files uploaded together and reviewed on one page, each its own batch."""

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Import of {self.created_at:%Y-%m-%d %H:%M}"

    def get_absolute_url(self):
        return reverse("import_group", kwargs={"pk": self.pk})

    def pending_batches(self):
        return self.batches.filter(status=BatchStatus.PARSED).select_related("account")


class ImportBatch(OwnedModel):
    """One uploaded statement file. Its rows wait for review, then become transactions (or are
    discarded); undo deletes those transactions. The file itself is never stored, only its
    SHA-256, so a re-imported file can be flagged."""

    group = models.ForeignKey(ImportGroup, on_delete=models.CASCADE, related_name="batches")
    account = models.ForeignKey(Account, on_delete=models.CASCADE, related_name="import_batches")
    parser = models.CharField(max_length=30, choices=Parser.choices)
    file_sha256 = models.CharField(max_length=64, db_index=True)
    status = models.CharField(
        max_length=10, choices=BatchStatus.choices, default=BatchStatus.PARSED
    )
    row_count = models.PositiveIntegerField(default=0)  # transaction rows found
    skipped_count = models.PositiveIntegerField(default=0)  # other lines after the header
    committed_count = models.PositiveIntegerField(default=0)  # transactions created
    first_date = models.DateField(null=True, blank=True)
    last_date = models.DateField(null=True, blank=True)
    committed_at = models.DateTimeField(null=True, blank=True)
    undone_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name_plural = "import batches"

    def __str__(self):
        return f"{self.get_parser_display()} · {self.first_date} to {self.last_date}"

    def clean(self):
        if self.account_id and self.account.user_id != self.user_id:
            raise ValidationError({"account": "Pick one of your own accounts."})
        if self.group_id and self.group.user_id != self.user_id:
            raise ValidationError({"group": "Add files to your own imports only."})

    @property
    def bank(self):
        from .parsers import BY_NAME

        return BY_NAME[self.parser].bank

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


class ImportRow(OwnedModel):
    """A parsed row waiting for review. Rows are deleted when the batch is confirmed or
    discarded, which purges their raw text (stale ones go after 7 days, from the daily cron)."""

    batch = models.ForeignKey(ImportBatch, on_delete=models.CASCADE, related_name="rows")
    position = models.PositiveIntegerField()  # order in the file
    date = models.DateField()
    amount = money_field()
    # The bank's text with identifiers already stripped.
    raw_description = EncryptedTextField(blank=True)
    merchant_name = models.CharField(max_length=100, validators=[no_account_numbers])
    # Suggested by the user's merchant rules; the review can change it.
    category = models.ForeignKey(
        Category, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        ordering = ["batch", "position"]

    def __str__(self):
        return f"{self.date} {self.merchant_name} {self.amount}"
