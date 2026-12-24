"""Invite lifecycle (codes are random, shown once, and stored only as a SHA-256 hash), sign-up
approval (signed review links, approve and decline, the stale-pending purge) and a user's
settings (audited through core)."""

import hashlib
import logging
import secrets
from datetime import timedelta

from allauth.account.adapter import get_adapter
from axes.utils import reset as reset_lockouts
from django.conf import settings
from django.core import signing
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.urls import reverse
from django.utils import timezone

from apps.core import audit
from apps.core import services as core_services

from . import deletion
from .models import Invite, User, UserSettings

logger = logging.getLogger(__name__)

DEFAULT_INVITE_DAYS = 7


def hash_code(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def create_invite(created_by=None, days=DEFAULT_INVITE_DAYS):
    """Returns (invite, code). The plaintext code exists only in the return value."""
    code = secrets.token_urlsafe(32)
    invite = Invite.objects.create(
        code_hash=hash_code(code),
        created_by=created_by,
        expires_at=timezone.now() + timedelta(days=days),
    )
    return invite, code


def find_usable_invite(code: str):
    invite = Invite.objects.filter(code_hash=hash_code(code)).first()
    return invite if invite and invite.is_usable else None


def usable_invite_by_id(invite_id):
    invite = Invite.objects.filter(pk=invite_id).first() if invite_id else None
    return invite if invite and invite.is_usable else None


def redeem_invite(invite_id, user) -> bool:
    """Marks the invite used by `user`. A conditional update, so only one signup can win."""
    now = timezone.now()
    updated = Invite.objects.filter(pk=invite_id, used_at__isnull=True, expires_at__gt=now).update(
        used_by=user, used_at=now
    )
    return updated == 1


def settings_for(user):
    """The user's UserSettings, or unsaved defaults when they never saved any."""
    if user is None or not user.is_authenticated:
        return UserSettings()
    return UserSettings.objects.filter(user=user).first() or UserSettings(user=user)


def term_mode_on(user):
    return settings_for(user).term_mode


def set_term_mode(actor, on, *, user=None):
    """Turns term mode on or off. Off hides the Terms page and term links; terms stay, and
    their income and expenses stay in the plan."""
    owner = user or actor.user
    core_services.check_can_write(actor, owner)
    current = UserSettings.objects.filter(user=owner).first()
    if current is None:
        return core_services.create(actor, UserSettings, user=owner, term_mode=on)
    return core_services.update(actor, current, term_mode=on)


def set_checklist_dismissed(actor, dismissed, *, user=None):
    """Hides the dashboard's getting-started checklist, or brings it back."""
    owner = user or actor.user
    core_services.check_can_write(actor, owner)
    current = UserSettings.objects.filter(user=owner).first()
    if current is None:
        return core_services.create(actor, UserSettings, user=owner, checklist_dismissed=dismissed)
    return core_services.update(actor, current, checklist_dismissed=dismissed)


def set_fhsa_settings(actor, *, opened_year, contributed_before, user=None):
    """The year the user's first FHSA opened and what went in before the app's records began,
    for the FHSA room estimate (planning/contributions.py). Either can be empty."""
    owner = user or actor.user
    core_services.check_can_write(actor, owner)
    fields = {"fhsa_opened_year": opened_year, "fhsa_contributed_before": contributed_before}
    current = UserSettings.objects.filter(user=owner).first()
    if current is None:
        return core_services.create(actor, UserSettings, user=owner, **fields)
    return core_services.update(actor, current, **fields)


def set_last_checkin_date(actor, day, *, user=None):
    """Records the last day of the latest week the daily cron has checked in on (written or
    skipped), so the next run knows which week is due."""
    owner = user or actor.user
    core_services.check_can_write(actor, owner)
    current = UserSettings.objects.filter(user=owner).first()
    if current is None:
        return core_services.create(actor, UserSettings, user=owner, last_checkin_date=day)
    return core_services.update(actor, current, last_checkin_date=day)


def set_last_summary_date(actor, day, *, user=None):
    """Records the last day of the latest month the daily cron has summarized (written or
    skipped), so the next run knows which months are due."""
    owner = user or actor.user
    core_services.check_can_write(actor, owner)
    current = UserSettings.objects.filter(user=owner).first()
    if current is None:
        return core_services.create(actor, UserSettings, user=owner, last_summary_date=day)
    return core_services.update(actor, current, last_summary_date=day)


# --- Sign-up approval (decisions.md, 2026-11-25 "Approved sign-up") ---

REVIEW_SALT = "users.signup_review"
REVIEW_MAX_AGE = timedelta(days=7)
PENDING_PURGE_AFTER = timedelta(days=14)
# At most this many a run, so a backlog can't use up the cron's time before the per-user jobs.
PENDING_PURGE_PER_RUN = 50


def review_token(user, admin):
    """A signed, timestamped link token for `admin` to review `user`'s sign-up. It carries the
    user's current approval value, so once anyone decides, every link for it stops working;
    nothing is stored. It also names the admin it was sent to, who becomes the decider."""
    payload = {"u": str(user.pk), "a": user.approval, "r": str(admin.pk)}
    return signing.TimestampSigner(salt=REVIEW_SALT).sign_object(payload)


def read_review_token(token):
    """(user id, approval value when signed, admin id), or None for a bad or expired token."""
    try:
        payload = signing.TimestampSigner(salt=REVIEW_SALT).unsign_object(
            token, max_age=REVIEW_MAX_AGE
        )
        return payload["u"], payload["a"], payload["r"]
    except (signing.BadSignature, KeyError, TypeError):
        return None


def signup_by_id(user_id):
    """The account a review link names (by its signed id), or None once it's deleted."""
    return User.objects.filter(pk=user_id).first()


def review_admins():
    """Who reviews sign-ups: every active staff superuser with an email address."""
    return User.objects.filter(is_superuser=True, is_staff=True, is_active=True).exclude(email="")


def _absolute(path):
    return settings.APP_BASE_URL.rstrip("/") + path


def notify_admins_of_signup(request, user):
    """Emails every reviewer a "Review sign-up" link for `user` (sent once their address is
    confirmed, users/signals.py). A mail failure is logged, never raised: the person's
    confirmation must still go through. Returns how many emails went out."""
    if not user.is_pending_approval:
        return 0
    sent = 0
    for admin in review_admins():
        url = _absolute(reverse("signup_review", args=[review_token(user, admin)]))
        context = {"signup_email": user.email, "signed_up_at": user.date_joined, "review_url": url}
        sent += _send_quietly(request, "users/email/signup_review", admin.email, context)
    if not sent:
        logger.warning("A sign-up is waiting for approval and no admin could be emailed.")
    return sent


def _send_quietly(request, template_prefix, email, context):
    """Sends one approval email. A failure is logged by template only (the exception text
    could carry the address) and never undoes the decision. Returns 1 if sent, else 0."""
    try:
        get_adapter(request).send_mail(template_prefix, email, context)
    except Exception:
        logger.error("Email %s failed", template_prefix)
        return 0
    return 1


def reviewer_by_id(admin_id):
    """The reviewer a link was sent to, while they're still one (an active staff superuser);
    a link sent to anyone who has since lost that is dead."""
    return review_admins().filter(pk=admin_id).first() if admin_id else None


def approve_signup(request, user_id, *, admin_id=None):
    """Approves a pending sign-up: active, approved, decided now by the reviewer whose link it
    was, audited, and emailed a sign-in link. A
    conditional update, so of two reviewers clicking at once only one decides. Clears any
    sign-in lockout on the address. Returns the
    user, or None when it was no longer pending."""
    decided_by = reviewer_by_id(admin_id)
    now = timezone.now()
    with transaction.atomic():
        updated = User.objects.filter(pk=user_id, approval="pending").update(
            approval="approved",
            is_active=True,
            approval_decided_at=now,
            approval_decided_by=decided_by,
        )
        if not updated:
            return None
        user = User.objects.get(pk=user_id)
        changes = {
            "approval": {"old": "pending", "new": "approved"},
            "is_active": {"old": False, "new": True},
            "approval_decided_by": {"old": None, "new": str(decided_by.pk) if decided_by else None},
        }
        audit.record(audit.Actor.system(), user, "approve_signup", user, changes)
    # Failed sign-ins from before approval (wrong passwords while waiting) never lock out a
    # newly opened account: its lockout records go, from every address.
    reset_lockouts(username=user.email.lower())
    context = {"login_url": _absolute(reverse("account_login"))}
    _send_quietly(request, "users/email/signup_approved", user.email, context)
    return user


def decline_signup(request, user_id):
    """Declines a pending sign-up: deletes the account and its address (users/deletion.py,
    leaving only the anonymous AccountDeletion trace) and tells the person. The row is locked
    while pending, so a concurrent approve or decline finds nothing to decide. Returns the
    AccountDeletion, or None when it was no longer pending."""
    with transaction.atomic():
        user = User.objects.select_for_update().filter(pk=user_id, approval="pending").first()
        if user is None:
            return None
        email = user.email
        record = deletion.delete_unapproved(user)
    logger.info("Sign-up declined: %s rows deleted.", record.rows_deleted)
    _send_quietly(request, "users/email/signup_declined", email, {})
    return record


def purge_stale_pending(budget, now=None):
    """Deletes accounts still pending (unconfirmed or undecided) 14 days after sign-up, one
    transaction each, at most PENDING_PURGE_PER_RUN a run and until the cron's time budget runs
    out (the rest go next run). Only inactive, non-staff accounts that own no Plaid keys or
    items are deleted (delete_unapproved revokes nothing); any other pending row is logged and
    left for a person. Logs a warning when sign-ups are waiting and nobody can be emailed to
    review them. Returns how many were deleted."""
    from apps.plaid_sync.models import PlaidCredentials, PlaidItem

    now = now or timezone.now()
    pending = User.objects.filter(approval="pending")
    if pending.exists() and not review_admins().exists():
        logger.warning("Sign-ups are waiting for approval and no active superuser has an email.")
    stale = pending.filter(date_joined__lt=now - PENDING_PURGE_AFTER)
    odd = stale.filter(
        Q(is_active=True)
        | Q(is_staff=True)
        | Q(is_superuser=True)
        | Exists(PlaidCredentials.objects.filter(user=OuterRef("pk")))
        | Exists(PlaidItem.objects.filter(user=OuterRef("pk")))
    )
    skipped = odd.count()
    if skipped:
        logger.warning(
            "Left %s stale pending sign-ups that are active, staff or own Plaid data.", skipped
        )
    deleted = 0
    ids = stale.exclude(pk__in=odd.values("pk")).values_list("pk", flat=True)
    for user_id in ids[:PENDING_PURGE_PER_RUN]:
        if budget.expired():
            break
        with transaction.atomic():
            user = (
                User.objects.select_for_update()
                .filter(pk=user_id, approval="pending", is_active=False)
                .first()
            )
            if user is not None:
                deletion.delete_unapproved(user)
                deleted += 1
    if deleted:
        logger.info("Purged %s stale pending sign-ups.", deleted)
    return deleted
