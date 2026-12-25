import re
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q

from apps.banking.models import Account, AccountType
from apps.core import dates
from apps.core.money import Currency
from apps.core.templatetags.money import signed_money
from apps.core.validators import no_account_numbers
from apps.transactions.models import Category, CategorySource

from .models import AmountStyle, BatchKind, ColumnMapping, ImportBatch, ImportGroup
from .parsers.mapped import DATE_FORMATS
from .services import MAX_FILE_BYTES

# Ready rows fold away from this many on.
FOLD_READY = 8

EMPTY_FILE = "This file is empty. Download it from your bank again."
PHOTO = (
    "This is a picture, and pictures can't be read. Download the statement itself from your bank, "
    "as Quicken (QFX), CSV or PDF."
)
# How PNG, JPEG, GIF, WebP and HEIC (an iPhone's photos) files start.
IMAGE = re.compile(
    rb"\x89PNG|\xff\xd8\xff|GIF8|RIFF....WEBP|....ftyp(?:hei|hev|mif|msf|avif)", re.S
)


class CheckForm(forms.Form):
    """A file to read and describe (ImportCheck); nothing is saved."""

    file = forms.FileField(error_messages={"empty": EMPTY_FILE})

    def clean_file(self):
        upload = self.cleaned_data["file"]
        if upload.size > MAX_FILE_BYTES:
            raise forms.ValidationError("Statement files can be at most 4 MB.")
        start = upload.read(12)
        upload.seek(0)
        if IMAGE.match(start):
            raise forms.ValidationError(PHOTO)
        return upload


class UploadForm(CheckForm):
    """A file and the account it goes into: a picked one, a new one described by the `new_*`
    fields, or neither, which leaves it to the file (see ImportUpload.account_for)."""

    account = forms.ModelChoiceField(
        queryset=Account.objects.none(),
        required=False,
        empty_label="Match it for me",
        help_text="Leave it to be matched by the statement's number, bank or transactions.",
    )
    file = forms.FileField(
        label="Statement file",
        error_messages={"empty": EMPTY_FILE},
        help_text=(
            "A Quicken (QFX), QuickBooks (QBO) or OFX download, a CSV, a PDF statement, or a "
            "brokerage activity export, up to 4 MB. It's read in memory, never stored."
        ),
        # With JavaScript, the upload page lets this pick several files (static/js/imports.js).
        widget=forms.ClearableFileInput(
            attrs={
                "accept": (
                    ".csv,.tsv,.txt,text/csv,.ofx,.qfx,.qbo,application/x-ofx,.pdf,application/pdf,.xls,application/vnd.ms-excel,.xlsx,"
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                ),
                "x-on:change": "picked",
            }
        ),
    )
    # Set when adding a file to an earlier upload's review.
    group = forms.ModelChoiceField(
        queryset=ImportGroup.objects.none(), required=False, widget=forms.HiddenInput
    )

    # A new account for the file, opened with the import (the upload page fills these from it).
    new_name = forms.CharField(
        max_length=100, required=False, validators=[no_account_numbers], label="Account name"
    )
    new_type = forms.ChoiceField(
        choices=[("", ""), *AccountType.choices], required=False, label="Type"
    )
    new_currency = forms.ChoiceField(
        choices=[("", ""), *Currency.choices], required=False, label="Currency"
    )
    new_institution = forms.CharField(
        max_length=100, required=False, validators=[no_account_numbers], label="Bank"
    )

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["account"].queryset = Account.objects.for_user(user).filter(archived=False)
        self.fields["group"].queryset = ImportGroup.objects.for_user(user)

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("new_type") and not cleaned.get("new_name"):
            self.add_error("new_name", "Name the new account.")
        return cleaned

    def new_account(self):
        """The new account's fields, or None when the form doesn't ask for one."""
        if self.cleaned_data["account"] or not self.cleaned_data["new_type"]:
            return None
        return {
            "name": self.cleaned_data["new_name"],
            "type": self.cleaned_data["new_type"],
            "currency": self.cleaned_data["new_currency"] or Currency.CAD,
            "institution_name": self.cleaned_data["new_institution"],
        }


@dataclass
class ReviewFile:
    """One file on the review: its rows as (row, include, category, rename), sorted into the ones
    worth a look, the ones that are ready, and the ones already there."""

    batch: ImportBatch
    rows: list
    offer: object = None  # a balances.Offer
    balance: object = None
    save: object = None

    @property
    def is_activity(self):
        return self.batch.kind == BatchKind.INVESTMENT_ACTIVITY

    @property
    def already(self):
        return [each for each in self.rows if each[0].is_duplicate]

    @property
    def look(self):
        return [each for each in self.rows if not each[0].is_duplicate and needs_a_look(each[0])]

    @property
    def ready(self):
        return [
            each for each in self.rows if not each[0].is_duplicate and not needs_a_look(each[0])
        ]

    @property
    def groups(self):
        """(key, title, help, rows, open) for the groups that have rows. The ready ones fold
        away when they're many: they're the ones there's nothing to do about."""
        ready = self.ready
        groups = [
            (
                "look",
                "Worth a look",
                "No category yet, or one we're less sure of.",
                self.look,
                True,
            ),
            ("ready", "Ready", self.ready_summary, ready, len(ready) <= FOLD_READY),
            (
                "already",
                "Already there",
                "They start unticked. Tick one only if it really happened twice.",
                self.already,
                False,
            ),
        ]
        return [group for group in groups if group[3]]

    @property
    def ready_summary(self):
        """ "Groceries 5, Dining 3": enough to spot a wrong one without opening the group."""
        names = Counter(
            "Transfer" if row.has_transfer_match else str(row.category) for row, *_ in self.ready
        )
        return ", ".join(f"{name} {count}" for name, count in names.most_common())

    @property
    def money_out(self):
        return -sum((row.amount for row, *_ in self.rows if row.amount < 0), Decimal(0))

    @property
    def money_in(self):
        return sum((row.amount for row, *_ in self.rows if row.amount > 0), Decimal(0))


def needs_a_look(row):
    """True for a row whose category is missing, the AI's, or borrowed from a rule for another
    merchant. Built-in rules (Loblaws is groceries) and matched transfers speak for themselves."""
    if row.has_transfer_match:
        return False
    if row.ai_category_id is not None or row.category_id is None:
        return True
    return row.is_low_confidence and row.category_source != CategorySource.RULE


def tick(what, row):
    """A row's tick box, named for a screen reader by what it imports."""
    day = dates.full(row.date) if row.batch.crosses_years else dates.month_day(row.date)
    label = f"Import {what}, {signed_money(row.amount)}, {day}"
    return forms.CheckboxInput(attrs={"aria-label": label})


class ReviewForm(forms.Form):
    """An include checkbox and a category picker per row, for every file in the review. Choices
    are built once, not per row, so a long statement doesn't run a query for every dropdown.
    Rows start ticked, except likely duplicates and a whole file that's already in another account
    (`batch.elsewhere`, set by the view). A brokerage activity file's rows (`activity_rows`) get an
    include checkbox only, and none when they're already in the ledger: those are always skipped.

    `offers` ({batch pk: balances.Offer}) adds each file's closing balance: an amount and a tick
    to save it. An offer with no amount has no tick: typing one is the answer."""

    def __init__(self, *args, user, rows, activity_rows=(), offers=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.rows = rows
        self.offers = offers or {}
        for pk, offer in self.offers.items():
            label = f"Balance on {offer.date:%b} {offer.date.day}"
            self.fields[f"balance_{pk}"] = forms.DecimalField(
                max_digits=14,
                decimal_places=2,
                required=False,
                initial=offer.amount,
                label=label,
                widget=forms.NumberInput(attrs={"aria-label": label, "x-on:input": "typedBalance"}),
            )
            if offer.amount is not None:
                self.fields[f"save_balance_{pk}"] = forms.BooleanField(
                    required=False, initial=offer.ticked, label="Update the balance"
                )
        self.activity_rows = list(activity_rows)
        for row in self.activity_rows:
            if not row.is_duplicate:
                what = f"{row.get_type_display()} {row.symbol or row.name}".strip()
                self.fields[f"activity_{row.pk}"] = forms.BooleanField(
                    required=False,
                    initial=not row.batch.elsewhere,
                    label="Import",
                    widget=tick(what, row),
                )
        suggested = {c for row in rows for c in (row.category_id, row.ai_category_id) if c}
        categories = (
            Category.objects.for_user(user)
            .filter(Q(archived=False) | Q(pk__in=suggested))
            .in_tree_order()
        )
        self.categories = {str(category.pk): category for category in categories}
        choices = [("", "Uncategorized")] + [(pk, str(c)) for pk, c in self.categories.items()]
        for row in rows:
            self.fields[f"include_{row.pk}"] = forms.BooleanField(
                required=False,
                initial=not row.is_duplicate and not row.batch.elsewhere,
                label="Import",
                widget=tick(row.merchant_name, row),
            )
            # The AI's suggestion, when there is one, is where the row starts.
            self.fields[f"category_{row.pk}"] = forms.ChoiceField(
                choices=choices,
                required=False,
                initial=str(row.ai_category_id or row.category_id or ""),
                label="Category",
                widget=forms.Select(attrs={"aria-label": f"Category for {row.merchant_name}"}),
            )
            if row.ai_merchant_name:
                self.fields[f"rename_{row.pk}"] = forms.BooleanField(
                    required=False, initial=True, label=f"Rename to {row.ai_merchant_name}"
                )

    def batches(self):
        """(batch, [(row, include, category, rename field or None), ...]) per file, in row
        order; for an activity file, (batch, [(row, include or None, None, None), ...])."""
        by_batch = {}
        for row in self.rows:
            rename = self[f"rename_{row.pk}"] if row.ai_merchant_name else None
            fields = (row, self[f"include_{row.pk}"], self[f"category_{row.pk}"], rename)
            by_batch.setdefault(row.batch, []).append(fields)
        for row in self.activity_rows:
            include = None if row.is_duplicate else self[f"activity_{row.pk}"]
            by_batch.setdefault(row.batch, []).append((row, include, None, None))
        return sorted(by_batch.items(), key=lambda item: item[0].created_at)

    def review_files(self):
        """A ReviewFile per file, in upload order."""
        found = []
        for batch, rows in self.batches():
            fields = {}
            if batch.pk in self.offers:
                fields["balance"] = self[f"balance_{batch.pk}"]
            if f"save_balance_{batch.pk}" in self.fields:
                fields["save"] = self[f"save_balance_{batch.pk}"]
            found.append(ReviewFile(batch, rows, self.offers.get(batch.pk), **fields))
        return found

    def clean(self):
        cleaned = super().clean()
        for pk, offer in self.offers.items():
            if f"balance_{pk}" not in cleaned or offer.amount is None:
                continue
            amount, ticked = cleaned[f"balance_{pk}"], cleaned.get(f"save_balance_{pk}")
            if ticked and amount is None:
                self.add_error(f"balance_{pk}", "Type the balance, or untick it.")
            elif not ticked and not offer.ticked and amount not in (None, offer.amount):
                # It started unticked, so a new amount alone doesn't say which was meant.
                self.add_error(f"balance_{pk}", "Tick it to save this balance, or clear it.")
        return cleaned

    def closing(self):
        """{batch pk: amount} for the balances left ticked, or typed where none was offered;
        None counts it again from the rows that were kept, which is what an untouched counted
        balance means."""
        found = {}
        for pk, offer in self.offers.items():
            amount = self.cleaned_data[f"balance_{pk}"]
            if amount is None or not self.cleaned_data.get(f"save_balance_{pk}", True):
                continue
            found[pk] = None if offer.counted and amount == offer.amount else amount
        return found

    def excluded(self):
        """Unticked rows of both kinds (duplicate activity rows are skipped anyway)."""
        return [row.pk for row in self.rows if not self.cleaned_data[f"include_{row.pk}"]] + [
            row.pk
            for row in self.activity_rows
            if not row.is_duplicate and not self.cleaned_data[f"activity_{row.pk}"]
        ]

    def renames(self):
        """Rows whose AI merchant name stayed ticked."""
        return {
            row.pk
            for row in self.rows
            if row.ai_merchant_name and self.cleaned_data[f"rename_{row.pk}"]
        }

    def chosen_categories(self):
        return {
            row.pk: self.categories.get(self.cleaned_data[f"category_{row.pk}"])
            for row in self.rows
        }


class MappingForm(forms.Form):
    """Which column is which, for a file no layout recognises or a saved mapping being edited.
    Column choices are indexes into `names`; a file with no header row also names its columns.
    The rules live in ColumnMapping.clean, so the form and the model can't disagree."""

    date_column = forms.TypedChoiceField(coerce=int, label="Date column")
    date_format = forms.ChoiceField(choices=DATE_FORMATS, label="Dates look like")
    description_column = forms.TypedChoiceField(coerce=int, label="Description column")
    # A select, not radios: several files' forms share the upload page's <form>, where radios
    # with the same name would form one group.
    amount_style = forms.ChoiceField(choices=AmountStyle.choices, label="Amounts")
    amount_column = forms.TypedChoiceField(
        coerce=int, empty_value=None, required=False, label="Amount column"
    )
    debit_column = forms.TypedChoiceField(
        coerce=int, empty_value=None, required=False, label="Money out column"
    )
    credit_column = forms.TypedChoiceField(
        coerce=int, empty_value=None, required=False, label="Money in column"
    )
    currency_column = forms.TypedChoiceField(
        coerce=int,
        empty_value=None,
        required=False,
        label="Currency column",
        help_text="Optional. Rows in another currency than the account are refused.",
    )
    balance_column = forms.TypedChoiceField(
        coerce=int,
        empty_value=None,
        required=False,
        label="Running balance column",
        help_text="Optional. Gives the closing balance to update the account with.",
    )

    VALUE_FIELDS = (
        "date_column",
        "date_format",
        "description_column",
        "amount_style",
        "amount_column",
        "debit_column",
        "credit_column",
        "currency_column",
        "balance_column",
    )

    def __init__(self, *args, names, has_header, samples=None, **kwargs):
        kwargs.setdefault("prefix", "map")
        super().__init__(*args, **kwargs)
        self.has_header = has_header
        self.names = list(names)
        self.samples = samples or [[] for _ in self.names]
        columns = [(str(index), f"{index + 1}. {name}") for index, name in enumerate(names)]
        for name in ("date_column", "description_column"):
            self.fields[name].choices = [("", "Pick a column")] + columns
        for name in (
            "amount_column",
            "debit_column",
            "credit_column",
            "currency_column",
            "balance_column",
        ):
            self.fields[name].choices = [("", "None")] + columns
        if not has_header:
            for index, name in enumerate(names):
                self.fields[f"name_{index}"] = forms.CharField(
                    max_length=40,
                    initial=name,
                    label=f"Name for column {index + 1}",
                    validators=[no_account_numbers],
                )

    @classmethod
    def for_preview(cls, preview, *args, **kwargs):
        kwargs.setdefault("initial", preview.guess())
        return cls(
            *args,
            names=preview.names,
            has_header=preview.has_header,
            samples=preview.samples,
            **kwargs,
        )

    @classmethod
    def for_mapping(cls, mapping, *args, **kwargs):
        initial = {name: getattr(mapping, name) for name in cls.VALUE_FIELDS}
        return cls(
            *args, names=mapping.names, has_header=mapping.has_header, initial=initial, **kwargs
        )

    def columns(self):
        """(number, name or its name field, samples) per column, for the template."""
        return [
            (index + 1, name if self.has_header else self[f"name_{index}"], self.samples[index])
            for index, name in enumerate(self.names)
        ]

    @property
    def has_samples(self):
        return any(self.samples)

    def value_fields(self):
        """The bound fields other than the column names."""
        return [self[name] for name in self.VALUE_FIELDS]

    def mapping_values(self):
        """ColumnMapping field values, plus `names` for a file with no header row."""
        values = {name: self.cleaned_data.get(name) for name in self.VALUE_FIELDS}
        if not self.has_header:
            values["names"] = [
                self.cleaned_data.get(f"name_{index}", "") for index in range(len(self.names))
            ]
        return values

    def clean(self):
        cleaned = super().clean()
        if self.errors:
            return cleaned
        values = self.mapping_values()
        names = values.pop("names", self.names)
        mapping = ColumnMapping(
            has_header=self.has_header,
            # A stand-in: the real header hash comes from the file, not the form.
            header_hash="header" if self.has_header else "",
            column_count=len(self.names),
            **values,
        )
        mapping.names = names
        try:
            mapping.clean()
        except ValidationError as error:
            for field, messages in error.message_dict.items():
                self.add_error(field if field in self.fields else None, messages)
        return cleaned
