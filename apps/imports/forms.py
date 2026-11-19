from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q

from apps.banking.models import Account
from apps.core.validators import no_account_numbers
from apps.transactions.models import Category

from .models import AmountStyle, ColumnMapping, ImportGroup
from .parsers.mapped import DATE_FORMATS
from .services import MAX_FILE_BYTES


class UploadForm(forms.Form):
    account = forms.ModelChoiceField(
        queryset=Account.objects.none(), help_text="The account this statement is for."
    )
    file = forms.FileField(
        label="Statement file",
        help_text=(
            "A CSV export, PDF statement, Qtrade activity .xls or Disnat activity .xlsx, up to "
            "4 MB. It's read in memory, never stored."
        ),
        # With JavaScript, the upload page lets this pick several files (static/js/imports.js).
        widget=forms.ClearableFileInput(
            attrs={
                "accept": (
                    ".csv,text/csv,.pdf,application/pdf,.xls,application/vnd.ms-excel,.xlsx,"
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                ),
                "x-on:change": "pick",
            }
        ),
    )
    # Set when adding a file to an earlier upload's review.
    group = forms.ModelChoiceField(
        queryset=ImportGroup.objects.none(), required=False, widget=forms.HiddenInput
    )

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["account"].queryset = Account.objects.for_user(user).filter(archived=False)
        self.fields["group"].queryset = ImportGroup.objects.for_user(user)

    def clean_file(self):
        upload = self.cleaned_data["file"]
        if upload.size > MAX_FILE_BYTES:
            raise forms.ValidationError("Statement files can be at most 4 MB.")
        return upload


class ReviewForm(forms.Form):
    """An include checkbox and a category picker per row, for every file in the review. Choices
    are built once, not per row, so a long statement doesn't run a query for every dropdown.
    A brokerage activity file's rows (`activity_rows`) get an include checkbox only, and none
    when they're already in the ledger: those are always skipped."""

    def __init__(self, *args, user, rows, activity_rows=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.rows = rows
        self.activity_rows = list(activity_rows)
        for row in self.activity_rows:
            if not row.is_duplicate:
                self.fields[f"activity_{row.pk}"] = forms.BooleanField(
                    required=False, initial=True, label="Import"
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
            # Likely duplicates start unticked.
            self.fields[f"include_{row.pk}"] = forms.BooleanField(
                required=False, initial=not row.is_duplicate, label="Import"
            )
            # The AI's suggestion, when there is one, is where the row starts.
            self.fields[f"category_{row.pk}"] = forms.ChoiceField(
                choices=choices,
                required=False,
                initial=str(row.ai_category_id or row.category_id or ""),
                label="Category",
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

    VALUE_FIELDS = (
        "date_column",
        "date_format",
        "description_column",
        "amount_style",
        "amount_column",
        "debit_column",
        "credit_column",
        "currency_column",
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
        for name in ("amount_column", "debit_column", "credit_column", "currency_column"):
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
