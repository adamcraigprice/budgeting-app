"""Every new user starts with the default categories."""

from django.conf import settings
from django.db.models.signals import post_save
from django.dispatch import receiver

from apps.core.audit import Actor


@receiver(post_save, sender=settings.AUTH_USER_MODEL, dispatch_uid="default_categories")
def add_default_categories(sender, instance, created, raw=False, **kwargs):
    if created and not raw:
        from . import services

        services.create_default_categories(Actor.system(), instance)
