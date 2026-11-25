"""Deleting an account and everything the app holds about its owner (PIPEDA erasure).

Order matters: Plaid first, because a revoke can't be rolled back and needs the stored keys,
and when Plaid can't be reached the delete stops with nothing else changed, so a retry
resumes (items already revoked stay gone). Then, in one transaction, the keys, the user row
(every owned row cascades from it), the lockout records carrying the email, the admin's
history of staff edits to the user, and the user's sessions. What stays is one
`AccountDeletion` row: when, and how much went. Nothing in it identifies the person.
"""

import logging

from axes.models import AccessAttempt, AccessFailureLog, AccessLog
from django.contrib.admin.models import LogEntry
from django.contrib.contenttypes.models import ContentType
from django.contrib.sessions.models import Session
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.ai.models import LLMCredential
from apps.core import services as core_services
from apps.plaid_sync import client as plaid_client
from apps.plaid_sync import services as plaid_services
from apps.plaid_sync.models import PlaidCredentials, PlaidItem

from .models import AccountDeletion, User

logger = logging.getLogger(__name__)


def check_plaid_reachable(user):
    """Raises the revoke's "try again" ValidationError when Plaid can't be reached with any of
    the user's keys that still have linked items. Read-only (Plaid's institution list), so the
    delete page can ask it after the password and before spending a 2FA code. Keys Plaid
    rejects are fine: their items are deleted here without a revoke."""
    for credentials in PlaidCredentials.objects.filter(user=user, items__isnull=False).distinct():
        try:
            plaid_client.validate(
                credentials.environment, credentials.client_id, credentials.secret
            )
        except plaid_client.Unreachable:
            raise ValidationError(plaid_services.REVOKE_UNREACHABLE) from None


def delete_account(actor):
    """Revokes the acting user's Plaid items, then deletes their keys, their data and their
    account. Raises ValidationError (Plaid's "try again") with the account intact when Plaid
    can't be reached. Returns the AccountDeletion record."""
    user = actor.user
    if user is None or user.pk is None:
        raise PermissionDenied("Only a user deletes their own account.")
    core_services.check_can_write(actor, user)

    plaid_items = PlaidItem.objects.filter(user=user).count()
    for credentials in PlaidCredentials.objects.filter(user=user):
        plaid_services.revoke_items(actor, credentials)

    with transaction.atomic():
        for credentials in PlaidCredentials.objects.filter(user=user):
            core_services.delete(actor, credentials)
        for key in LLMCredential.objects.filter(user=user):
            core_services.delete(actor, key)
        record = erase(user, plaid_items=plaid_items)
    logger.info("Account deleted: %s rows, %s Plaid items.", record.rows_deleted, plaid_items)
    return record


def delete_unapproved(user):
    """Deletes a sign-up that was declined or left pending too long (users/services.py). It
    has no keys or linked banks yet (a pending account can't sign in), so it's the same
    delete minus Plaid; the default categories made at sign-up cascade with the user row."""
    return erase(user)


def erase(user, plaid_items=0):
    """The user row (every owned row cascades from it), the lockout records carrying the
    email, the admin's history of staff edits to the user and the user's sessions, then the
    anonymous AccountDeletion trace, all in one transaction (the caller's, when it has one)."""
    email = user.email
    user_id = str(user.pk)
    with transaction.atomic():
        rows, _ = user.delete()
        # Staff edits of this user in the admin: the entry belongs to the staff member, so it
        # doesn't cascade, but it names the user (object_repr is their email).
        admin_history = LogEntry.objects.filter(
            content_type=ContentType.objects.get_for_model(User), object_id=user_id
        )
        rows += admin_history.delete()[0]
        for model in (AccessAttempt, AccessFailureLog, AccessLog):
            deleted, _ = model.objects.filter(username__iexact=email).delete()
            rows += deleted
        rows += _delete_sessions(user_id)
        return AccountDeletion.objects.create(rows_deleted=rows, plaid_items=plaid_items)


def _delete_sessions(user_id):
    """Signs the user out everywhere. Sessions only name their user inside the signed
    payload, so each live one is opened."""
    deleted = 0
    for session in Session.objects.filter(expire_date__gte=timezone.now()):
        if session.get_decoded().get("_auth_user_id") == user_id:
            session.delete()
            deleted += 1
    return deleted
