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

# Groups whose accounts hold investments (holdings, investment activity).
INVESTMENT_GROUPS = {AccountGroup.REGISTERED, AccountGroup.NON_REGISTERED}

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


class SecurityType(models.TextChoices):
    EQUITY = "equity"
    ETF = "etf", "ETF"
    MUTUAL_FUND = "mutual_fund", "Mutual fund"
    FIXED_INCOME = "fixed_income", "Fixed income"
    CASH = "cash"
    CRYPTO = "crypto", "Cryptocurrency"
    DERIVATIVE = "derivative"
    OTHER = "other"


# Quantities and prices carry more places than money (fractional shares, crypto).
def quantity_field(**kwargs):
    return models.DecimalField(max_digits=24, decimal_places=8, **kwargs)


class Security(OwnedModel):
    """Something an investment account holds, as Plaid describes it. Each user has their own
    rows (an institution's own securities can be private to it). ISIN, CUSIP and SEDOL are
    never stored."""

    plaid_security_id = models.CharField(max_length=100)
    name = models.CharField(max_length=200, blank=True, validators=[no_account_numbers])
    ticker = models.CharField(max_length=30, blank=True, validators=[no_account_numbers])
    type = models.CharField(max_length=15, choices=SecurityType.choices)
    is_cash_equivalent = models.BooleanField(default=False)

    # Securities entered by hand have no Plaid ID; they get this prefix and a random suffix.
    MANUAL_PREFIX = "manual:"

    class Meta:
        verbose_name_plural = "securities"
        constraints = [
            models.UniqueConstraint(
                fields=["user", "plaid_security_id"], name="one_security_per_plaid_id"
            )
        ]

    def __str__(self):
        return self.ticker or self.name or "Security"

    @property
    def is_manual(self):
        return self.plaid_security_id.startswith(self.MANUAL_PREFIX)


class HoldingSource(models.TextChoices):
    PLAID = "plaid", "Plaid"
    MANUAL = "manual", "Entered by hand"
    DERIVED = "derived", "Derived from imported activity"


class HoldingSnapshot(OwnedModel):
    """What an investment account held on a date: one row per security, in the holding's own
    currency (a CAD account can hold USD securities). A later refresh on the same date
    replaces that date's rows, whoever saved them (Plaid's holdings win over a hand-entered
    snapshot of the same day)."""

    account = models.ForeignKey(Account, on_delete=models.CASCADE, related_name="holdings")
    date = models.DateField()
    security = models.ForeignKey(Security, on_delete=models.CASCADE, related_name="holdings")
    quantity = quantity_field()
    price = quantity_field(null=True, blank=True)
    value = money_field()
    currency = currency_field()
    source = models.CharField(
        max_length=7, choices=HoldingSource.choices, default=HoldingSource.PLAID
    )
    # What was paid for the quantity held (average cost), when known: derived holdings only.
    book_cost = money_field(null=True, blank=True)

    class Meta:
        ordering = ["-date", "-value"]
        constraints = [
            models.UniqueConstraint(
                fields=["account", "date", "security"], name="one_holding_per_account_date"
            )
        ]

    def __str__(self):
        return f"{self.date} {self.security} {self.value} {self.currency}"

    def clean(self):
        if self.account_id and self.account.user_id != self.user_id:
            raise ValidationError("A holding belongs to its account's owner.")
        if self.security_id and self.security.user_id != self.user_id:
            raise ValidationError("A holding's security belongs to its owner.")


class InvestmentType(models.TextChoices):
    BUY = "buy"
    SELL = "sell"
    CASH = "cash"
    FEE = "fee"
    TRANSFER = "transfer"
    CANCEL = "cancel"


class InvestmentTransaction(OwnedModel):
    """A buy, sell, cash movement (contribution, dividend, withdrawal), fee or transfer in an
    investment account, from Plaid's Investments product or an imported brokerage activity file
    (`import_batch` set, and `plaid_investment_transaction_id` is `import:<fingerprint>`, see
    `apps.imports.activity.fingerprint`). Kept apart from `Transaction`, so it
    never counts in budgets or charts. `amount` is the cash effect on the account in the
    transaction's currency: negative is cash out (a buy), positive is cash in (a sale or a
    contribution). `is_contribution` marks money put into a registered account."""

    account = models.ForeignKey(
        Account, on_delete=models.CASCADE, related_name="investment_transactions"
    )
    plaid_investment_transaction_id = models.CharField(max_length=100)
    date = models.DateField()
    security = models.ForeignKey(
        Security,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="investment_transactions",
    )
    type = models.CharField(max_length=10, choices=InvestmentType.choices)
    # Plaid's finer label: contribution, deposit, dividend, withdrawal, interest, ...
    subtype = models.CharField(max_length=40, blank=True)
    quantity = quantity_field(default=0)
    price = quantity_field(null=True, blank=True)
    amount = money_field()
    fees = money_field(default=0)
    currency = currency_field()
    # Plaid's description with identifiers stripped.
    description = EncryptedTextField(blank=True)
    is_contribution = models.BooleanField(default=False)
    import_batch = models.ForeignKey(
        "imports.ImportBatch",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="investment_transactions",
    )

    IMPORT_PREFIX = "import:"

    class Meta:
        ordering = ["-date", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["account", "plaid_investment_transaction_id"],
                name="one_investment_transaction_per_plaid_id",
            )
        ]

    def __str__(self):
        return f"{self.date} {self.type} {self.amount} {self.currency}"

    @property
    def moves_units(self):
        """Buys, sells and transfers move units of a security; for cash rows and fees Plaid's
        quantity is just the cash amount."""
        return self.type in {InvestmentType.BUY, InvestmentType.SELL, InvestmentType.TRANSFER}

    def clean(self):
        if self.account_id and self.account.user_id != self.user_id:
            raise ValidationError("An investment transaction belongs to its account's owner.")
        if self.security_id and self.security.user_id != self.user_id:
            raise ValidationError("An investment transaction's security belongs to its owner.")
        if self.import_batch_id and self.import_batch.user_id != self.user_id:
            raise ValidationError("An investment transaction's import belongs to its owner.")
        if self.import_batch_id and self.import_batch.account_id != self.account_id:
            raise ValidationError(
                "An imported investment transaction belongs to its file's account."
            )
