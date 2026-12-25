"""The getting-started checklist on the dashboard. Nothing is stored but the dismissal
(`UserSettings.checklist_dismissed`): each step is done when the user's own data says so."""

from dataclasses import dataclass

from allauth.mfa.models import Authenticator
from django.urls import reverse

from apps.ai import setup as ai_setup
from apps.ai.models import AISettings
from apps.banking.models import Account
from apps.budgets.models import Budget
from apps.planning.models import IncomePeriod
from apps.transactions.models import Transaction

from . import services


@dataclass(frozen=True)
class Step:
    key: str
    title: str
    help: str
    links: tuple  # (label, url) pairs
    done: bool
    optional: bool = False


@dataclass(frozen=True)
class Checklist:
    steps: tuple
    dismissed: bool

    @property
    def done_count(self):
        return sum(step.done for step in self.steps)

    @property
    def next(self):
        """The first step still to do that isn't optional: the one the card is about."""
        return next((step for step in self.steps if not step.done and not step.optional), None)

    @property
    def complete(self):
        """Every step that isn't optional is done."""
        return all(step.done for step in self.steps if not step.optional)

    @property
    def visible(self):
        return not self.dismissed and not self.complete


def checklist(user):
    """The steps for `user`, each marked done from their own rows only."""
    settings = services.settings_for(user)
    steps = (
        # First, because it does the next step too: the quickest way to a Home with numbers.
        Step(
            "transactions",
            "Bring in a statement from your bank",
            "Download one from your bank's website, then choose it here or drop it anywhere on "
            "this page. It adds the account and its transactions in one go.",
            (("Choose a statement", reverse("import_upload")),),
            Transaction.objects.for_user(user).exists(),
        ),
        Step(
            "accounts",
            "Add your accounts",
            "A statement adds its own account. Add cash and anything else by hand, or link a "
            "bank through Plaid so it updates by itself (that takes a Plaid account of your own).",
            (
                ("Add an account by hand", reverse("account_create")),
                ("Plaid setup guide", reverse("plaid_guide")),
            ),
            Account.objects.for_user(user).exists(),
        ),
        Step(
            "income",
            "Add your income",
            "What you're paid and how often, so your plan knows what's coming in.",
            (("Add income", reverse("income_create")),),
            IncomePeriod.objects.for_user(user).exists(),
        ),
        Step(
            "budget",
            "Set your first budget",
            "An amount for a category, such as groceries. Home then says what's safe to spend "
            "today.",
            (("Set a budget", reverse("budget_create")),),
            Budget.objects.for_user(user).exists(),
        ),
        Step(
            "two_factor",
            "Turn on two-factor sign-in",
            "Signing in then asks for a code from an app on your phone as well as your password.",
            (("Two-factor authentication", reverse("mfa_index")),),
            Authenticator.objects.filter(user=user).exists(),
            optional=True,
        ),
        Step(
            "ai",
            "Turn on the AI assistant",
            "Off unless you turn it on, and only with your own key. It suggests; you confirm.",
            (("AI settings", reverse("ai_settings")),),
            AISettings.objects.for_user(user).filter(enabled=True).exists(),
            optional=True,
        ),
        Step(
            "setup_chat",
            "Set up with AI",
            "A chat that goes topic by topic (accounts, income, bills, budgets, goals) and "
            "proposes each for you to confirm. Needs the AI assistant on.",
            (("Set up with AI", reverse("ai_setup")),),
            ai_setup.finished(user),
            optional=True,
        ),
    )
    return Checklist(steps=steps, dismissed=settings.checklist_dismissed)
