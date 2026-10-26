from django import forms
from django.core.validators import RegexValidator

from apps.budgets.models import Budget, SinkingFund
from apps.core.forms import OwnedModelForm
from apps.plaid_sync.forms import KEY_ATTRS

from . import routing
from .models import Provider

key_format = RegexValidator(
    r"^[A-Za-z0-9_\-]{20,200}$",
    "Paste the key exactly as the provider shows it: letters, digits, dashes and underscores.",
)
account_id_format = RegexValidator(
    r"^[0-9a-fA-F]{32}$", "A Cloudflare account ID is 32 letters and digits (0-9, a-f)."
)


class KeyForm(forms.Form):
    """Plain form: a key is never pre-filled and never shown back, not even after an error."""

    api_key = forms.CharField(
        label="API key",
        max_length=200,
        validators=[key_format],
        widget=forms.PasswordInput(attrs={**KEY_ATTRS, "autocomplete": "new-password"}),
        help_text="Only its last 4 characters are shown after it's saved.",
    )
    account_id = forms.CharField(
        label="Account ID",
        max_length=32,
        validators=[account_id_format],
        widget=forms.PasswordInput(attrs={**KEY_ATTRS, "autocomplete": "off"}),
        help_text="On the Workers AI page of your Cloudflare dashboard, under Use REST API.",
    )

    def __init__(self, *args, provider, **kwargs):
        super().__init__(*args, **kwargs)
        if provider == Provider.CLOUDFLARE:
            self.fields["api_key"].label = "API token"
        else:
            del self.fields["account_id"]


class ModelsForm(forms.Form):
    """The default provider and a model per task, offered only from providers the user holds a
    working key for. A blank pick means the default provider's model for that task."""

    provider = forms.ChoiceField(
        label="Default provider",
        help_text="Its default models run every task you don't pick a model for.",
    )

    def __init__(self, *args, connected, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["provider"].choices = [(p, Provider(p).label) for p in connected]
        groups = [
            (
                Provider(provider).label,
                [
                    (routing.choice_value(provider, m.id), f"{m.label} ({m.size})")
                    for m in routing.MODELS[provider]
                ],
            )
            for provider in connected
        ]
        for task in routing.TASKS:
            self.fields[f"task_{task.key}"] = forms.ChoiceField(
                label=task.label,
                required=False,
                choices=[("", f"Default ({task.size} model)"), *groups],
            )

    def task_models(self):
        return {task.key: self.cleaned_data.get(f"task_{task.key}", "") for task in routing.TASKS}


class TokenCapForm(forms.Form):
    monthly_token_cap = forms.IntegerField(
        label="Monthly token limit",
        min_value=routing.MIN_MONTHLY_TOKEN_CAP,
        max_value=routing.MAX_MONTHLY_TOKEN_CAP,
        help_text="Tokens sent and received per calendar month, across every AI feature. "
        "When it's reached, AI waits until next month or until you raise it.",
    )


class BudgetProposalForm(OwnedModelForm):
    """Tweaking a proposed budget: its amount, period and start (the category is what the
    proposal is about, so it stays)."""

    class Meta:
        model = Budget
        fields = ["amount", "period", "start_date"]
        widgets = {"start_date": forms.DateInput(attrs={"type": "date"})}
        labels = {"amount": "Amount (CAD)", "period": "Per"}


class GoalChangeForm(OwnedModelForm):
    """Tweaking a proposed change to a goal: its new target and date (the goal stays)."""

    class Meta:
        model = SinkingFund
        fields = ["target_amount", "target_date"]
        widgets = {"target_date": forms.DateInput(attrs={"type": "date"})}
        labels = {"target_date": "Target date"}
