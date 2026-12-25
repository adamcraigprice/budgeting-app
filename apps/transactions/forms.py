from django import forms
from django.db.models import Q
from django.forms.models import ModelChoiceIterator
from django.utils import timezone

from apps.banking.cash import NEW_CASH, called_cash, cash_account, new_cash_account
from apps.banking.models import Account
from apps.core import dates
from apps.core.forms import OwnedModelForm
from apps.core.templatetags.money import in_currency
from apps.core.validators import no_account_numbers, plausible_date

from . import search
from .models import (
    LABEL_HELP,
    Category,
    OneOff,
    RegisteredFlow,
    Transaction,
    TransactionKind,
    auto_registered_flow,
)
from .services import AUTO_FLOW

ONE_OFF_HELP = (
    "One-off spending (a trip, a big single purchase) is left out of forecasts. Automatic "
    "spots large purchases for you."
)


def category_choices(user, current=None):
    """The user's active categories in tree order, plus `current` even if it's archived."""
    keep = Q(archived=False) | Q(pk=getattr(current, "pk", None))
    return Category.objects.for_user(user).filter(keep).in_tree_order()


class CategoryForm(OwnedModelForm):
    class Meta:
        model = Category
        fields = ["name", "kind", "parent", "color"]
        widgets = {"name": forms.TextInput}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        parents = Category.objects.for_user(self.user).filter(parent=None, archived=False)
        if not self.instance._state.adding:
            parents = parents.exclude(pk=self.instance.pk)
        self.fields["parent"].queryset = parents.order_by("name")
        self.fields["parent"].empty_label = "None (top level)"


class CategoryDeleteForm(forms.Form):
    move_to = forms.ModelChoiceField(
        queryset=Category.objects.none(),
        required=False,
        empty_label="Leave them uncategorized",
        label="Move its transactions to",
    )

    def __init__(self, *args, category, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["move_to"].queryset = category_choices(category.user).exclude(pk=category.pk)


class OneOffChoiceMixin:
    """The One-off choice is optional: a post without it keeps the row's current choice."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["one_off"].required = False

    def clean_one_off(self):
        return self.cleaned_data.get("one_off") or self.instance.one_off


CASH = "cash"  # the add form's choice for a Cash account the user doesn't have yet


class _AccountsAndCash(ModelChoiceIterator):
    def __iter__(self):
        yield from super().__iter__()
        if self.field.offers_cash:
            yield CASH, NEW_CASH


class AccountField(forms.ModelChoiceField):
    """The user's accounts and, once `also_cash` is given the user, a Cash account that's made
    when the form is saved. Offered only while they have none; from a page opened before they
    had one, it's that one."""

    iterator = _AccountsAndCash
    offers_cash = False
    cash_for = None

    def also_cash(self, user):
        self.cash_for, self.offers_cash = user, not called_cash(user)
        self.queryset = self.queryset  # the choices again, now with Cash

    def to_python(self, value):
        if value == CASH and self.cash_for is not None:
            return cash_account(self.cash_for) or new_cash_account(self.cash_for)
        return super().to_python(value)


class TransactionForm(OneOffChoiceMixin, OwnedModelForm):
    """The amount is entered as a positive number plus spent/received, and stored signed."""

    direction = forms.ChoiceField(
        choices=[("out", "Spent (money out)"), ("in", "Received (money in)")],
        widget=forms.RadioSelect,
        initial="out",
    )

    class Meta:
        model = Transaction
        fields = ["account", "date", "merchant_name", "amount", "category", "one_off", "notes"]
        field_classes = {"account": AccountField}
        widgets = {
            "date": forms.DateInput(attrs={"type": "date"}),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }
        help_texts = {"merchant_name": "Who you paid or who paid you.", "one_off": ONE_OFF_HELP}

    # What someone knows first; the account and date are usually right as they start.
    field_order = [
        "amount",
        "direction",
        "merchant_name",
        "account",
        "date",
        "category",
        "one_off",
        "notes",
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        instance = self.instance
        accounts = Account.objects.for_user(self.user).filter(
            Q(archived=False) | Q(pk=instance.account_id)
        )
        self.fields["account"].queryset = accounts
        self.fields["category"].queryset = category_choices(self.user, instance.category)
        self.fields["category"].empty_label = "Uncategorized"
        self.fields["amount"].widget.attrs["min"] = "0.01"
        self.fields["amount"].help_text = "Without a sign; pick spent or received below."
        self.fields["date"].validators.append(plausible_date)
        if not instance._state.adding:
            self.initial["amount"] = abs(instance.amount)
            self.initial["direction"] = "out" if instance.amount < 0 else "in"
            return
        self.fields["account"].also_cash(self.user)
        if not accounts:
            self.initial["account"] = CASH  # the only choice there is
        if self.initial.get("date") is None:  # model_to_dict gives the new instance's None
            self.initial["date"] = timezone.localdate()

    def _get_validation_exclusions(self):
        exclude = super()._get_validation_exclusions()
        account = self.cleaned_data.get("account")
        if account is not None and account._state.adding:
            exclude.add("account")  # a Cash account is saved with the transaction, not before
        return exclude

    def clean(self):
        cleaned = super().clean()
        amount, direction = cleaned.get("amount"), cleaned.get("direction")
        if amount is not None:
            if amount <= 0:
                self.add_error("amount", "Enter an amount above zero.")
            elif direction == "out":
                cleaned["amount"] = -amount
        if cleaned.get("account"):
            # The model checks the currency matches the account; the service copies it.
            self.instance.currency = cleaned["account"].currency
        return cleaned


class SyncedTransactionForm(OneOffChoiceMixin, OwnedModelForm):
    """Imported and synced rows: only the merchant, category and notes change."""

    class Meta:
        model = Transaction
        fields = ["merchant_name", "category", "one_off", "notes"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 3})}
        help_texts = {"one_off": ONE_OFF_HELP}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = category_choices(self.user, self.instance.category)
        self.fields["category"].empty_label = "Uncategorized"


class RecategorizeForm(forms.Form):
    category = forms.ModelChoiceField(
        queryset=Category.objects.none(), required=False, empty_label="Uncategorized"
    )

    def __init__(self, *args, transaction, **kwargs):
        super().__init__(*args, **kwargs)
        field = self.fields["category"]
        field.queryset = category_choices(transaction.user, transaction.category)
        field.initial = transaction.category_id


class RegisteredFlowForm(forms.Form):
    """How a TFSA, FHSA or RRSP row counts toward contribution room, or the automatic rule."""

    flow = forms.ChoiceField(widget=forms.RadioSelect, label="Counts toward room as")

    def __init__(self, *args, transaction, **kwargs):
        super().__init__(*args, **kwargs)
        auto = RegisteredFlow(auto_registered_flow(transaction)).label
        field = self.fields["flow"]
        field.choices = [
            (AUTO_FLOW, f"Work it out automatically (now: {auto.lower()})"),
            (RegisteredFlow.CONTRIBUTION, "A contribution (uses room)"),
            (RegisteredFlow.WITHDRAWAL, "A withdrawal"),
            (RegisteredFlow.NONE, "Neither (interest, a dividend, a move between my own accounts)"),
        ]
        field.initial = (
            transaction.registered_flow if transaction.registered_flow_set_by_user else AUTO_FLOW
        )


class OneOffForm(forms.Form):
    one_off = forms.ChoiceField(
        choices=OneOff.choices, widget=forms.RadioSelect, label="One-off", help_text=ONE_OFF_HELP
    )


class TransferForm(forms.Form):
    pair = forms.ModelChoiceField(
        queryset=Transaction.objects.none(),
        required=False,
        blank=True,  # without it a radio list leaves "None of these" out
        widget=forms.RadioSelect,
        empty_label="None of these",
        label="Its other half",
    )

    def __init__(self, *args, candidates, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["pair"].queryset = candidates
        self.fields["pair"].label_from_instance = lambda t: (
            f"{dates.full(t.date)} · {t.account} · {t.merchant_name} · "
            f"{in_currency(t.amount, t.currency)}"
        )


UNCATEGORIZED = "none"


class TransactionFilterForm(forms.Form):
    account = forms.ModelChoiceField(
        queryset=Account.objects.none(), required=False, empty_label="All accounts"
    )
    category = forms.ChoiceField(required=False)
    kind = forms.ChoiceField(choices=[("", "All kinds"), *TransactionKind.choices], required=False)
    start = forms.DateField(
        label="From", required=False, widget=forms.DateInput(attrs={"type": "date"})
    )
    end = forms.DateField(
        label="To", required=False, widget=forms.DateInput(attrs={"type": "date"})
    )
    q = forms.CharField(
        label="Search",
        required=False,
        max_length=200,
        error_messages={"max_length": "That search is too long: use at most 200 characters."},
    )

    # The fields under "Filters"; the search box is on its own above them.
    FILTERS = ("account", "category", "kind", "start", "end")

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.search = search.Search()
        self.fields["account"].queryset = Account.objects.for_user(user)
        self.categories = list(Category.objects.for_user(user).in_tree_order())
        self.fields["category"].choices = [
            ("", "All categories"),
            (UNCATEGORIZED, "Uncategorized"),
            *((str(c.pk), str(c)) for c in self.categories),
        ]

    def filter(self, transactions):
        if not self.is_valid():
            return transactions
        data = self.cleaned_data
        if data["account"]:
            transactions = transactions.filter(account=data["account"])
        if data["category"] == UNCATEGORIZED:
            transactions = transactions.filter(category=None)
        elif data["category"]:
            # A parent includes its subcategories.
            transactions = transactions.filter(
                Q(category=data["category"]) | Q(category__parent=data["category"])
            )
        if data["kind"]:
            transactions = transactions.filter(kind=data["kind"])
        if data["start"]:
            transactions = transactions.filter(date__gte=data["start"])
        if data["end"]:
            transactions = transactions.filter(date__lte=data["end"])
        self.search = search.parse(data["q"], timezone.localdate())
        return self.search.filter(transactions, self.fields["account"].queryset)

    @property
    def filter_fields(self):
        return [self[name] for name in self.FILTERS]

    def active(self):
        """What narrows the list, each with the URL parameters it changes to take it away:
        [(label, {name: value or None})]."""
        if not self.is_valid():
            return []
        data, found = self.cleaned_data, []
        for part in self.search.parts:
            found.append((part.label, {"q": self.search.without(part) or None}))
        labels = {
            "account": lambda value: value.name,
            "category": lambda value: dict(self.fields["category"].choices).get(value, value),
            "kind": lambda value: TransactionKind(value).label,
            "start": lambda value: f"from {dates.full(value)}",
            "end": lambda value: f"to {dates.full(value)}",
        }
        for name in self.FILTERS:
            if data[name]:
                found.append((labels[name](data[name]), {name: None}))
        return found


class LabelForm(forms.Form):
    """A label for an e-transfer counterparty, such as "Rent". Never the person's name."""

    label = forms.CharField(
        max_length=100,
        validators=[no_account_numbers],
        help_text=LABEL_HELP,
        widget=forms.TextInput(attrs={"placeholder": "Rent", "autocomplete": "off"}),
    )
