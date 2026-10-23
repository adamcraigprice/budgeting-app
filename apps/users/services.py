"""Invite lifecycle. Codes are random, shown once, and stored only as a SHA-256 hash."""

import hashlib
import secrets
from datetime import timedelta

from django.utils import timezone

from .models import Invite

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
