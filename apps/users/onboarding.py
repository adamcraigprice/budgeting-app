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
        Step(
            "accounts",
            "Add your accounts",
            "Link a bank with your own Plaid keys, or add accounts by hand. Plaid is optional.",
            (
                ("Plaid setup guide", reverse("plaid_guide")),
                ("Add an account by hand", reverse("account_create")),
            ),
            Account.objects.for_user(user).exists(),
        ),
        Step(
            "transactions",
            "Bring in your transactions",
            "Linked banks sync on their own. For the rest, import CSV or PDF statements.",
            (("Import statements", reverse("import_upload")),),
            Transaction.objects.for_user(user).exists(),
        ),
        Step(
            "income",
            "Add your income",
            "Pay as dated periods, so a co-op term, a school term or a salary all fit.",
            (("Monthly plan", reverse("plan")),),
            IncomePeriod.objects.for_user(user).exists(),
        ),
        Step(
            "budget",
            "Set your first budget",
            "A daily, weekly or monthly amount for a category, with what's safe to spend today.",
            (("Budgets", reverse("budget_list")),),
            Budget.objects.for_user(user).exists(),
        ),
        Step(
            "two_factor",
            "Turn on two-factor sign-in",
            "An authenticator app code at sign-in, with recovery codes in case you lose it.",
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
