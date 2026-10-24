from django import forms
from django.db.models import Q

from apps.banking.models import Account
from apps.transactions.models import Category

from .services import MAX_FILE_BYTES


class UploadForm(forms.Form):
    account = forms.ModelChoiceField(
        queryset=Account.objects.none(), help_text="The account this statement is for."
    )
    file = forms.FileField(
        label="Statement file",
        help_text="A CSV export, up to 4 MB. It's read in memory and never stored.",
        widget=forms.ClearableFileInput(attrs={"accept": ".csv,text/csv"}),
    )

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["account"].queryset = Account.objects.for_user(user).filter(archived=False)

    def clean_file(self):
        upload = self.cleaned_data["file"]
        if upload.size > MAX_FILE_BYTES:
            raise forms.ValidationError("Statement files can be at most 4 MB.")
        return upload


class ReviewForm(forms.Form):
    """An include checkbox and a category picker per row. Choices are built once, not per row,
    so a long statement doesn't run a query for every dropdown."""

    def __init__(self, *args, batch, rows, **kwargs):
        super().__init__(*args, **kwargs)
        self.rows = rows
        suggested = {row.category_id for row in rows if row.category_id}
        categories = (
            Category.objects.for_user(batch.user)
            .filter(Q(archived=False) | Q(pk__in=suggested))
            .in_tree_order()
        )
        self.categories = {str(category.pk): category for category in categories}
        choices = [("", "Uncategorized")] + [(pk, str(c)) for pk, c in self.categories.items()]
        for row in rows:
            self.fields[f"include_{row.pk}"] = forms.BooleanField(
                required=False, initial=True, label="Import"
            )
            self.fields[f"category_{row.pk}"] = forms.ChoiceField(
                choices=choices,
                required=False,
                initial=str(row.category_id or ""),
                label="Category",
            )

    def row_fields(self):
        for row in self.rows:
            yield row, self[f"include_{row.pk}"], self[f"category_{row.pk}"]

    def excluded(self):
        return [row.pk for row in self.rows if not self.cleaned_data[f"include_{row.pk}"]]

    def chosen_categories(self):
        return {
            row.pk: self.categories.get(self.cleaned_data[f"category_{row.pk}"])
            for row in self.rows
        }
