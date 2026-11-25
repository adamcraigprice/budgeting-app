"""Sign-up approval hooks (registered in UsersConfig.ready())."""

from allauth.account.signals import email_confirmed
from django.dispatch import receiver

from . import services


@receiver(email_confirmed, dispatch_uid="notify_admins_of_signup")
def notify_admins_when_confirmed(sender, request, email_address, **kwargs):
    """Admins hear about a pending sign-up only once its address is confirmed, so a made-up
    address costs one confirmation email, not one to every admin (Brevo's free plan sends 300
    a day)."""
    user = email_address.user
    if user.is_pending_approval:
        services.notify_admins_of_signup(request, user)
