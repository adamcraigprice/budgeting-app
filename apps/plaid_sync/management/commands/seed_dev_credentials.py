"""DEBUG only: stores the dev-only keys from .env (or the environment) as one user's own
encrypted credentials, through the same services as the Bank connections and AI settings pages
(so each provider checks its key first). This command and scripts/preflight.sh are the only code
allowed to read these variables (tests/test_no_global_keys.py). Each provider is seeded when its
variables are set and skipped when none are."""

import os

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.ai import services as ai_services
from apps.ai.models import LLMCredential
from apps.core.audit import Actor
from apps.plaid_sync import services
from apps.plaid_sync.models import Environment, PlaidCredentials
from apps.users.models import User

# provider: (key variable, account ID variable or None)
LLM_VARIABLES = {
    "groq": ("GROQ_API_KEY", None),
    "cloudflare": ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID"),
    "anthropic": ("ANTHROPIC_API_KEY", None),
    "opencode_go": ("OPENCODE_API_KEY", None),
}


class Command(BaseCommand):
    help = (
        "DEBUG only: save PLAID_CLIENT_ID/PLAID_SECRET and any of GROQ_API_KEY, "
        "CLOUDFLARE_ACCOUNT_ID + CLOUDFLARE_API_TOKEN, ANTHROPIC_API_KEY and OPENCODE_API_KEY "
        "as a dev user's own keys."
    )

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True, help="The dev user who owns the keys.")
        parser.add_argument(
            "--disconnect",
            action="store_true",
            help="Allow a different client ID to disconnect that user's linked institutions.",
        )

    def handle(self, *args, email, disconnect, **options):
        if not settings.DEBUG:
            raise CommandError("Refusing to run: seed_dev_credentials only runs with DEBUG on.")
        user = User.objects.filter(email=email.lower()).first()
        if user is None:
            raise CommandError(f"No user with the email {email}.")
        actor = Actor.for_user(user)

        seeded = self.seed_plaid(actor, user, disconnect)
        for provider, (key_var, account_var) in LLM_VARIABLES.items():
            seeded = self.seed_llm(actor, user, provider, key_var, account_var) or seeded
        if not seeded:
            raise CommandError(
                "Nothing to seed: set PLAID_CLIENT_ID and PLAID_SECRET, or an LLM key "
                "(GROQ_API_KEY, CLOUDFLARE_ACCOUNT_ID + CLOUDFLARE_API_TOKEN, ANTHROPIC_API_KEY, "
                "OPENCODE_API_KEY)."
            )

    def seed_plaid(self, actor, user, disconnect):
        environment = os.environ.get("PLAID_ENV", Environment.SANDBOX)
        client_id = os.environ.get("PLAID_CLIENT_ID", "")
        secret = os.environ.get("PLAID_SECRET", "")
        if not client_id and not secret:
            return False
        if environment not in Environment.values:
            raise CommandError("PLAID_ENV must be sandbox or production.")
        if not client_id or not secret:
            raise CommandError("Set both PLAID_CLIENT_ID and PLAID_SECRET in .env.")
        existing = PlaidCredentials.objects.filter(user=user, environment=environment).first()
        try:
            if existing:
                credentials = services.replace_keys(
                    actor, existing, client_id, secret, disconnect=disconnect
                )
            else:
                credentials = services.connect(actor, environment, client_id, secret)
        except ValidationError as error:
            raise CommandError(" ".join(error.messages)) from None
        self.stdout.write(
            f"Saved {credentials} for {user.email}: {credentials.get_status_display()} "
            f"(client ID {credentials.client_id_hint}, secret {credentials.secret_hint})."
        )
        return True

    def seed_llm(self, actor, user, provider, key_var, account_var):
        api_key = os.environ.get(key_var, "")
        account_id = os.environ.get(account_var, "") if account_var else ""
        if not api_key and not account_id:
            return False
        if not api_key or (account_var and not account_id):
            raise CommandError(f"Set both {key_var} and {account_var} in .env.")
        existing = LLMCredential.objects.filter(user=user, provider=provider).first()
        try:
            if existing:
                credential = ai_services.replace_key(actor, existing, api_key, account_id)
            else:
                credential = ai_services.connect_key(actor, provider, api_key, account_id)
        except ValidationError as error:
            raise CommandError(" ".join(error.messages)) from None
        self.stdout.write(
            f"Saved the {credential.get_provider_display()} key for {user.email} "
            f"(key {credential.api_key_hint}). Turn AI on in AI settings to use it."
        )
        return True
