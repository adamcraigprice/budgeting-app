"""DEBUG and a local database only: creates the made-up demo user (demo@example.com, "Alex",
a co-op student) for the showcase's screenshots and videos, through the app's own services and
statement import (apps/core/demo/). Never touches another user."""

from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.core.demo import seed
from apps.core.demo.guard import database_problem

DEFAULT_SAMPLES = Path(settings.BASE_DIR) / "scripts" / "showcase" / "samples"


class Command(BaseCommand):
    help = (
        "DEBUG only: create the demo user demo@example.com with several months of fake "
        "statements, budgets, funds, a goal, terms, income and holdings."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--reset",
            action="store_true",
            help="Delete the demo user (and only the demo user) first, then create it again.",
        )
        parser.add_argument(
            "--hold-back-samples",
            action="store_true",
            help="Leave this month's sample statements unimported, for the import video.",
        )
        parser.add_argument(
            "--samples",
            default=str(DEFAULT_SAMPLES),
            help="Where to write this month's sample statements (default: %(default)s).",
        )

    def handle(self, *args, reset, hold_back_samples, samples, **options):
        problem = database_problem()
        if problem:
            raise CommandError(f"Refusing to run: {problem}")
        if reset and seed.reset():
            self.stdout.write(f"Deleted the demo user {seed.DEMO_EMAIL}.")
        if seed.demo_user() is not None:
            self.stdout.write(
                f"The demo user {seed.DEMO_EMAIL} already exists: nothing changed. "
                "Use --reset to create it again."
            )
            return
        seeded = seed.seed(timezone.localdate(), hold_back_samples=hold_back_samples)
        paths = seed.write_samples(seeded, Path(samples))
        story = seeded.story
        self.stdout.write(
            f"Created {seed.DEMO_EMAIL} (password: {seed.DEMO_PASSWORD}) with "
            f"{len(story.rows)} statement rows from {story.start} to {story.last_day}."
        )
        held = " (not imported: upload them in the review)" if hold_back_samples else ""
        self.stdout.write(f"Sample statements for this month{held}:")
        for path in paths:
            self.stdout.write(f"  {path}")
