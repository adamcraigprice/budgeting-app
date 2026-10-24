"""DEBUG only: stores the dev-only keys from .env (or the environment) as one user's own
encrypted credentials, through the same services as the Bank connections page. This command and
scripts/preflight.sh are the only code allowed to read these variables
(tests/test_no_global_keys.py). LLM keys join it in Milestone 3."""

import os

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.core.audit import Actor
from apps.plaid_sync import services
from apps.plaid_sync.models import Environment, PlaidCredentials
from apps.users.models import User


class Command(BaseCommand):
    help = "DEBUG only: save PLAID_CLIENT_ID/PLAID_SECRET as a dev user's own Plaid keys."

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
        environment = os.environ.get("PLAID_ENV", Environment.SANDBOX)
        client_id = os.environ.get("PLAID_CLIENT_ID", "")
        secret = os.environ.get("PLAID_SECRET", "")
        if environment not in Environment.values:
            raise CommandError("PLAID_ENV must be sandbox or production.")
        if not client_id or not secret:
            raise CommandError("Set PLAID_CLIENT_ID and PLAID_SECRET in .env first.")
        user = User.objects.filter(email=email.lower()).first()
        if user is None:
            raise CommandError(f"No user with the email {email}.")

        actor = Actor.for_user(user)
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
