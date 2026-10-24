"""DEBUG only: compares the model IDs in apps/ai/routing.py with each provider's live model
list, using one user's own saved keys (no key from the environment). Providers the user has no
working key for are skipped."""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.ai import keycheck, routing
from apps.ai.models import CredentialStatus, LLMCredential, Provider
from apps.users.models import User


class Command(BaseCommand):
    help = "DEBUG only: check routing.py's model IDs against each provider's live model list."

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True, help="The user whose keys to use.")

    def handle(self, *args, email, **options):
        if not settings.DEBUG:
            raise CommandError("Refusing to run: check_ai_models only runs with DEBUG on.")
        user = User.objects.filter(email=email.lower()).first()
        if user is None:
            raise CommandError(f"No user with the email {email}.")
        credentials = {
            c.provider: c
            for c in LLMCredential.objects.for_user(user).filter(status=CredentialStatus.CONNECTED)
        }
        missing_any = False
        for provider in Provider.values:
            label = Provider(provider).label
            credential = credentials.get(provider)
            if credential is None:
                self.stdout.write(f"{label}: skipped (no working key saved).")
                continue
            try:
                live = keycheck.list_models(provider, credential.api_key, credential.account_id)
            except keycheck.Rejected:
                self.stdout.write(f"{label}: the provider rejected the saved key.")
                missing_any = True
                continue
            except keycheck.Unreachable:
                self.stdout.write(f"{label}: couldn't reach the provider.")
                missing_any = True
                continue
            missing = sorted(routing.all_model_ids(provider) - live)
            if missing:
                missing_any = True
                self.stdout.write(f"{label}: not in the live list: {', '.join(missing)}")
            else:
                self.stdout.write(f"{label}: all {len(routing.MODELS[provider])} models offered.")
        if missing_any:
            raise CommandError("Some model IDs couldn't be confirmed.")
