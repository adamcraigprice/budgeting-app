from django.core.management.base import BaseCommand

from apps.core.audit import Actor
from apps.transactions import services
from apps.transactions.models import Category
from apps.users.models import User


class Command(BaseCommand):
    help = "Gives the default categories to users who have no categories (made before signup did)."

    def handle(self, *args, **options):
        users = User.objects.exclude(pk__in=Category.objects.values("user"))
        count = 0
        for user in users:
            services.create_default_categories(Actor.system(), user)
            count += 1
        self.stdout.write(f"Added default categories for {count} user(s).")
