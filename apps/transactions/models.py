from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Coalesce, Lower
from django.urls import reverse

from apps.banking.models import Account, AccountType
from apps.core.fields import BlindIndexField, EncryptedTextField
from apps.core.models import OwnedModel, OwnedQuerySet
from apps.core.money import currency_field, money_field
from apps.core.validators import no_account_numbers


def merchant_key(name):
    """How merchant rules and "the same merchant" compare names: case and spacing don't count."""
    return " ".join((name or "").split()).casefold()


class CategoryKind(models.TextChoices):
    EXPENSE = "expense"
    INCOME = "income"
    TRANSFER = "transfer"


class Color(models.TextChoices):
    """A fixed palette (charts map names to colours), so no colour ever needs an inline style."""

    SLATE = "slate"
    RED = "red"
    ORANGE = "orange"
    AMBER = "amber"
    GREEN = "green"
    TEAL = "teal"
    BLUE = "blue"
    INDIGO = "indigo"
    PURPLE = "purple"
    PINK = "pink"


class CategoryQuerySet(OwnedQuerySet):
    def active(self):
        return self.filter(archived=False)

    def in_tree_order(self):
        """Each top-level category followed by its subcategories, alphabetically."""
        return self.select_related("parent").order_by(
            Lower(Coalesce("parent__name", "name")),
            F("parent").asc(nulls_first=True),
            Lower("name"),
        )


class Category(OwnedModel):
    """A spending, income or transfer category. Subcategories go one level deep."""

    name = models.CharField(max_length=60, validators=[no_account_numbers])
    kind = models.CharField(
        max_length=10, choices=CategoryKind.choices, default=CategoryKind.EXPENSE
    )
    parent = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="children",
        help_text="Optional. Makes this a subcategory.",
    )
    color = models.CharField(max_length=10, choices=Color.choices, default=Color.SLATE)
    archived = models.BooleanField(default=False)

    objects = CategoryQuerySet.as_manager()

    class Meta:
        verbose_name_plural = "categories"
        constraints = [
            models.UniqueConstraint(
                "user",
                Lower("name"),
                name="unique_category_name_per_user",
                violation_error_message="You already have a category with this name.",
            )
        ]

    def __str__(self):
        return f"{self.parent.name} › {self.name}" if self.parent_id else self.name

    def clean(self):
        parent = self.parent
        if parent is None:
            return
        if parent.user_id != self.user_id:
            raise ValidationError({"parent": "Pick one of your own categories."})
        if parent.pk == self.pk:
            raise ValidationError({"parent": "A category can't be its own parent."})
        if parent.parent_id:
            raise ValidationError({"parent": "Subcategories go one level deep."})
        if parent.kind != self.kind:
            raise ValidationError({"parent": "A subcategory has the same kind as its parent."})
        if not self._state.adding and self.children.exists():
            raise ValidationError({"parent": "This category has subcategories of its own."})

    def get_absolute_url(self):
        return reverse("category_update", kwargs={"pk": self.pk})


class TransactionKind(models.TextChoices):
    EXPENSE = "expense"
    INCOME = "income"
    TRANSFER = "transfer"
    INVESTMENT = "investment"


class CategorySource(models.TextChoices):
    USER = "user"
    LEARNED = "learned"
    RULE = "rule"
    PLAID = "plaid"
    AI = "ai", "AI"


class RegisteredFlow(models.TextChoices):
    """How a row in a TFSA, FHSA or RRSP counts toward contribution room."""

    CONTRIBUTION = "contribution"
    WITHDRAWAL = "withdrawal"
    NONE = "none", "Neither"


# Account types whose rows count toward contribution room (planning/contributions.py).
REGISTERED_TYPES = frozenset({AccountType.TFSA, AccountType.FHSA, AccountType.RRSP})


def auto_registered_flow(transaction):
    """The flow a row gets unless the user picked one: in a TFSA, FHSA or RRSP, money in is a
    contribution and money out a withdrawal, except rows in an income category (interest,
    dividends) and a transfer linked to another of the user's accounts of the same type
    (moving money between two TFSAs is neither). Every other account's rows are neither."""
    amount = Decimal(str(transaction.amount or 0))  # a create() may pass a string
    if transaction.account.type not in REGISTERED_TYPES or not amount:
        return RegisteredFlow.NONE
    if transaction.category_id and transaction.category.kind == CategoryKind.INCOME:
        return RegisteredFlow.NONE
    if transaction.transfer_pair_id:
        pair_type = (
            Transaction.objects.filter(pk=transaction.transfer_pair_id)
            .values_list("account__type", flat=True)
            .first()
        )
        if pair_type == transaction.account.type:
            return RegisteredFlow.NONE
    return RegisteredFlow.CONTRIBUTION if amount > 0 else RegisteredFlow.WITHDRAWAL


class OneOff(models.TextChoices):
    """The user's say on whether a row is one-off spending, left out of forecasts
    (`transactions/oneoffs.py`). Automatic rows are worked out when read, never stored."""

    AUTO = "auto", "Automatic"
    YES = "yes", "Always one-off"
    NO = "no", "Never one-off"


class TransactionSource(models.TextChoices):
    MANUAL = "manual"
    IMPORT = "import"
    PLAID = "plaid"


class Transaction(OwnedModel):
    """Money in (positive) or out (negative) of an account, in the account's currency.

    `kind` follows the category (a transfer category makes a transfer), or the sign when
    uncategorized. Imported rows point at their batch, so undoing it deletes them.
    `registered_flow` (TFSA, FHSA and RRSP rows) is worked out on every save
    (`auto_registered_flow`) unless the user picked it (`registered_flow_set_by_user`).
    """

    account = models.ForeignKey(Account, on_delete=models.CASCADE, related_name="transactions")
    date = models.DateField()
    amount = money_field()
    currency = currency_field()
    merchant_name = models.CharField("merchant", max_length=100, validators=[no_account_numbers])
    # Set on save from merchant_name; rules and "other transactions from this merchant" use it.
    merchant_key = models.CharField(max_length=100, editable=False, db_index=True)
    # The bank's text with identifiers stripped; imports and Plaid fill it, manual rows leave it.
    raw_description = EncryptedTextField(blank=True)
    description_hash = BlindIndexField(blank=True)
    # Blind index of an e-transfer's counterparty (`cleaning.counterparty`), for labels.
    counterparty_hash = BlindIndexField(blank=True)
    category = models.ForeignKey(
        Category, on_delete=models.SET_NULL, null=True, blank=True, related_name="transactions"
    )
    category_source = models.CharField(max_length=10, choices=CategorySource.choices, blank=True)
    confidence = models.DecimalField(max_digits=3, decimal_places=2, null=True, blank=True)
    kind = models.CharField(max_length=10, choices=TransactionKind.choices)
    # Both halves of a transfer point at each other.
    transfer_pair = models.OneToOneField(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    source = models.CharField(
        max_length=10, choices=TransactionSource.choices, default=TransactionSource.MANUAL
    )
    import_batch = models.ForeignKey(
        "imports.ImportBatch",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        editable=False,
        related_name="transactions",
    )
    notes = EncryptedTextField(blank=True, validators=[no_account_numbers])
    # Plaid's ID for a synced row; a pending row takes its posted ID when it posts.
    plaid_transaction_id = models.CharField(max_length=100, blank=True, editable=False)
    pending = models.BooleanField(default=False, editable=False)
    # Contribution room: set on save from the account, sign, category and transfer link, or
    # the user's pick (only in a registered account).
    registered_flow = models.CharField(
        "counts toward room as",
        max_length=12,
        choices=RegisteredFlow.choices,
        default=RegisteredFlow.NONE,
        editable=False,
    )
    registered_flow_set_by_user = models.BooleanField(default=False, editable=False)
    # Forecasts leave one-offs out (oneoffs.py); only the user sets this, auto is the rule.
    one_off = models.CharField("one-off", max_length=4, choices=OneOff.choices, default=OneOff.AUTO)

    class Meta:
        ordering = ["-date", "-created_at"]
        indexes = [models.Index(fields=["user", "-date"])]
        constraints = [
            models.UniqueConstraint(
                fields=["account", "plaid_transaction_id"],
                condition=~Q(plaid_transaction_id=""),
                name="one_transaction_per_plaid_id",
            )
        ]

    def __str__(self):
        return f"{self.date} {self.merchant_name} {self.amount} {self.currency}"

    def save(self, *args, **kwargs):
        self.fill_in()
        super().save(*args, **kwargs)

    def fill_in(self):
        """Sets the fields worked out from the others; rows saved in bulk need it too."""
        self.merchant_key = merchant_key(self.merchant_name)
        if self.account.type not in REGISTERED_TYPES:
            self.registered_flow_set_by_user = False
        if not self.registered_flow_set_by_user:
            self.registered_flow = auto_registered_flow(self)

    @property
    def is_registered(self):
        return self.account.type in REGISTERED_TYPES

    def clean(self):
        errors = {}
        if self.account_id:
            if self.account.user_id != self.user_id:
                errors["account"] = "Pick one of your own accounts."
            elif self.currency != self.account.currency:
                errors["currency"] = "A transaction is in its account's currency."
        if self.category_id and self.category.user_id != self.user_id:
            errors["category"] = "Pick one of your own categories."
        pair = self.transfer_pair
        if pair is not None:
            if pair.user_id != self.user_id or pair.pk == self.pk:
                errors["transfer_pair"] = "Pick another of your own transactions."
            elif pair.account_id == self.account_id:
                errors["transfer_pair"] = "A transfer's other half is in another account."
        if errors:
            raise ValidationError(errors)

    @property
    def is_editable_in_full(self):
        """Imported and synced rows keep the date, amount and account their source gave them."""
        return self.source == TransactionSource.MANUAL

    def get_absolute_url(self):
        return reverse("transaction_detail", kwargs={"pk": self.pk})


class RuleSource(models.TextChoices):
    LEARNED = "learned"
    DEFAULT = "default"
    AI = "ai", "AI"


class MerchantRule(OwnedModel):
    """Transactions from this merchant go in this category. Learned when the user recategorizes;
    default and accepted-AI rules arrive with import intelligence and AI suggestions."""

    merchant_key = models.CharField(max_length=100)
    category = models.ForeignKey(Category, on_delete=models.CASCADE, related_name="rules")
    source = models.CharField(max_length=10, choices=RuleSource.choices, default=RuleSource.LEARNED)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "merchant_key"], name="one_rule_per_merchant")
        ]

    def __str__(self):
        return f"{self.merchant_key} → {self.category}"

    def clean(self):
        if self.category_id and self.category.user_id != self.user_id:
            raise ValidationError({"category": "Pick one of your own categories."})


LABEL_HELP = "Don't type the person's name; labels are stored in plain text."


class MerchantLabel(OwnedModel):
    """The user's name for an e-transfer counterparty ("Rent"). The person's name is never
    stored: only its blind index, which matches `Transaction.counterparty_hash`. A label
    becomes the merchant of that person's transfers, sent and received."""

    counterparty_hash = BlindIndexField()
    label = models.CharField(max_length=100, validators=[no_account_numbers], help_text=LABEL_HELP)

    class Meta:
        ordering = ["label"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "counterparty_hash"], name="one_label_per_counterparty"
            )
        ]

    def __str__(self):
        return self.label

    def clean(self):
        if not self.counterparty_hash:
            raise ValidationError("A label needs the person it's for.")

    def get_absolute_url(self):
        return reverse("label_update", kwargs={"pk": self.pk})


class MerchantAlias(OwnedModel):
    """A tidier name the user accepted for a merchant (from an AI suggestion): rows whose
    cleaned merchant has `merchant_key` show `name` instead, in later imports and syncs too.
    Rules then match the tidy name."""

    merchant_key = models.CharField(max_length=100)
    name = models.CharField(max_length=100, validators=[no_account_numbers])

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "merchant aliases"
        constraints = [
            models.UniqueConstraint(fields=["user", "merchant_key"], name="one_alias_per_merchant")
        ]

    def __str__(self):
        return f"{self.merchant_key} → {self.name}"


class TransferDismissal(OwnedModel):
    """The user said these two opposite amounts aren't one transfer between their accounts, so
    `transfers.possible` doesn't offer them again and a sync doesn't link them."""

    money_out = models.ForeignKey(Transaction, on_delete=models.CASCADE, related_name="+")
    money_in = models.ForeignKey(Transaction, on_delete=models.CASCADE, related_name="+")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["money_out", "money_in"], name="one_dismissal_per_transfer_pair"
            )
        ]

    def __str__(self):
        return f"Not a transfer: {self.money_out} and {self.money_in}"

    def clean(self):
        if {self.money_out.user_id, self.money_in.user_id} != {self.user_id}:
            raise ValidationError("Pick two of your own transactions.")


def transfer_candidates(transaction, days=5):
    """Unpaired transactions that could be the other half: opposite amount, same currency,
    another account, within `days` days."""
    window = (transaction.date - timedelta(days=days), transaction.date + timedelta(days=days))
    return (
        Transaction.objects.filter(
            user=transaction.user_id,
            currency=transaction.currency,
            amount=-transaction.amount,
            date__range=window,
            transfer_pair__isnull=True,
        )
        .exclude(Q(pk=transaction.pk) | Q(account=transaction.account_id))
        .select_related("account")
    )
