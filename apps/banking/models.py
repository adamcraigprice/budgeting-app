from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import OuterRef, Subquery
from django.urls import reverse

from apps.core.fields import EncryptedTextField
from apps.core.models import OwnedModel, OwnedQuerySet
from apps.core.money import currency_field, money_field
from apps.core.validators import no_account_numbers


class Source(models.TextChoices):
    MANUAL = "manual"
    PLAID = "plaid"


class AccountGroup(models.TextChoices):
    CASH = "cash"
    REGISTERED = "registered"
    NON_REGISTERED = "non_registered", "Non-registered"
    DEBT = "debt"


class AccountType(models.TextChoices):
    CHEQUING = "chequing"
    SAVINGS = "savings"
    CREDIT_CARD = "credit_card", "Credit card"
    LINE_OF_CREDIT = "line_of_credit", "Line of credit"
    LOAN = "loan"
    TFSA = "tfsa", "TFSA"
    FHSA = "fhsa", "FHSA"
    RRSP = "rrsp", "RRSP"
    NON_REGISTERED = "non_registered", "Non-registered investment"
    OTHER = "other"


TYPE_GROUPS = {
    AccountType.CHEQUING: AccountGroup.CASH,
    AccountType.SAVINGS: AccountGroup.CASH,
    AccountType.OTHER: AccountGroup.CASH,
    AccountType.CREDIT_CARD: AccountGroup.DEBT,
    AccountType.LINE_OF_CREDIT: AccountGroup.DEBT,
    AccountType.LOAN: AccountGroup.DEBT,
    AccountType.TFSA: AccountGroup.REGISTERED,
    AccountType.FHSA: AccountGroup.REGISTERED,
    AccountType.RRSP: AccountGroup.REGISTERED,
    AccountType.NON_REGISTERED: AccountGroup.NON_REGISTERED,
}

last4_validator = RegexValidator(r"^\d{4}$", "Enter exactly the last 4 digits.")


class AccountQuerySet(OwnedQuerySet):
    def with_latest_balance(self):
        latest = BalanceSnapshot.objects.filter(account=OuterRef("pk")).order_by("-date")
        return self.annotate(
            latest_balance=Subquery(latest.values("balance")[:1]),
            latest_balance_date=Subquery(latest.values("date")[:1]),
        )


class Account(OwnedModel):
    """A bank, card, loan or investment account. A Plaid account (source plaid) points at its
    item and Plaid's account_id; when the item is disconnected `plaid_item` becomes null and
    the account and its history stay."""

    source = models.CharField(max_length=10, choices=Source.choices, default=Source.MANUAL)
    name = EncryptedTextField(validators=[no_account_numbers])
    last4 = EncryptedTextField("last 4 digits", blank=True, validators=[last4_validator])
    notes = EncryptedTextField(blank=True, validators=[no_account_numbers])
    type = models.CharField(max_length=20, choices=AccountType.choices)
    currency = currency_field()
    institution_name = models.CharField(max_length=100, blank=True, validators=[no_account_numbers])
    include_in_net_worth = models.BooleanField(default=True)
    archived = models.BooleanField(default=False)
    plaid_item = models.ForeignKey(
        "plaid_sync.PlaidItem",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="accounts",
    )
    plaid_account_id = models.CharField(max_length=100, blank=True)

    objects = AccountQuerySet.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["plaid_item", "plaid_account_id"],
                condition=models.Q(plaid_item__isnull=False),
                name="one_account_per_plaid_account",
            )
        ]

    def __str__(self):
        return f"{self.name} ····{self.last4}" if self.last4 else self.name

    @property
    def group(self):
        return TYPE_GROUPS[self.type]

    @property
    def is_plaid(self):
        return self.source == Source.PLAID

    def get_group_display(self):
        return self.group.label

    @property
    def is_debt(self):
        """Debt balances are stored as the positive amount owed; net worth subtracts them."""
        return self.group == AccountGroup.DEBT

    def get_absolute_url(self):
        return reverse("account_detail", kwargs={"pk": self.pk})

    def clean(self):
        if self.plaid_item_id and self.plaid_item.user_id != self.user_id:
            raise ValidationError("An account belongs to its Plaid item's owner.")


class BalanceSnapshot(OwnedModel):
    """An account's balance on a date, in the account's currency (amount owed for debt)."""

    account = models.ForeignKey(Account, on_delete=models.CASCADE, related_name="balances")
    date = models.DateField()
    balance = money_field()
    currency = currency_field()
    source = models.CharField(max_length=10, choices=Source.choices, default=Source.MANUAL)

    class Meta:
        ordering = ["-date"]
        constraints = [
            models.UniqueConstraint(fields=["account", "date"], name="one_balance_per_account_date")
        ]

    def __str__(self):
        return f"{self.date} {self.balance} {self.currency}"

    def clean(self):
        if self.account_id and self.account.user_id != self.user_id:
            raise ValidationError("A balance belongs to its account's owner.")
        if self.account_id and self.currency != self.account.currency:
            raise ValidationError("A balance is in its account's currency.")
