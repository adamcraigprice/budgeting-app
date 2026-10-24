from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.urls import reverse

from apps.users import services


class Command(BaseCommand):
    help = "Create a one-time signup invite and print its link (the code is shown only once)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--days",
            type=int,
            default=services.DEFAULT_INVITE_DAYS,
            help=f"Days until the invite expires (default {services.DEFAULT_INVITE_DAYS}).",
        )

    def handle(self, *args, days, **options):
        if days < 1:
            raise CommandError("--days must be at least 1.")
        invite, code = services.create_invite(days=days)
        url = settings.APP_BASE_URL.rstrip("/") + reverse("accept_invite", args=[code])
        expires = invite.expires_at.strftime("%Y-%m-%d %H:%M %Z")
        self.stdout.write(f"Invite link (expires {expires}, works once):\n{url}")
