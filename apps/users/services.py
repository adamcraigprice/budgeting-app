"""Invite lifecycle (codes are random, shown once, and stored only as a SHA-256 hash) and a
user's settings (audited through core)."""

import hashlib
import secrets
from datetime import timedelta

from django.utils import timezone

from apps.core import services as core_services

from .models import Invite, UserSettings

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
