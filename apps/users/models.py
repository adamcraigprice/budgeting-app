import uuid
from decimal import Decimal

from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from apps.core.models import OwnedModel
from apps.core.money import money_field

from .managers import UserManager


class User(AbstractBaseUser, PermissionsMixin):
    """Custom user from the first migration: UUID primary key, email login, no username."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(unique=True)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    date_joined = models.DateTimeField(default=timezone.now)
    # Sign-up approval: a sign-up without an invite is saved pending and inactive until a
    # superuser approves it (a declined one is deleted, so there's no "declined"). Everyone
    # else (invite sign-ups, createsuperuser, accounts made before approval existed) is approved.
    approval = models.CharField(
        max_length=8,
        choices=[("approved", "Approved"), ("pending", "Pending")],
        default="approved",
        editable=False,
    )
    approval_decided_at = models.DateTimeField(null=True, blank=True, editable=False)
    approval_decided_by = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        editable=False,
        on_delete=models.SET_NULL,
        related_name="approvals_decided",
    )

    objects = UserManager()

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = []

    def __str__(self):
        return self.email

    @property
    def is_pending_approval(self):
        return self.approval == "pending"

    def save(self, *args, **kwargs):
        self.email = UserManager.normalize_email(self.email)
        super().save(*args, **kwargs)


class Invite(models.Model):
    """A one-time signup link. Only the SHA-256 of the code is stored; the code is shown once."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code_hash = models.CharField(max_length=64, unique=True, editable=False)
    created_by = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL, related_name="invites_created"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    used_by = models.OneToOneField(
        User, null=True, blank=True, on_delete=models.SET_NULL, related_name="invite_used"
    )
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Invite {str(self.id)[:8]}"

    @property
    def is_usable(self):
        return self.used_at is None and self.expires_at > timezone.now()


class UserSettings(OwnedModel):
    """A user's app settings, made the first time they save any. Without a row the defaults
    apply (`services.settings_for`). Turning a mode off only hides its pages: nothing is
    deleted and no migration runs."""

    # Co-op and school terms on the Terms page, term links on income and expenses, and the
    # chat's term tool.
    term_mode = models.BooleanField(default=False)
    # Contribution room (planning/contributions.py): FHSA room starts the year the first FHSA
    # opens, and what went in before the app's own records counts toward the lifetime limit.
    fhsa_opened_year = models.PositiveSmallIntegerField(
        "year your first FHSA opened",
        null=True,
        blank=True,
        validators=[MinValueValidator(2023), MaxValueValidator(2100)],
    )
    fhsa_contributed_before = money_field(
        null=True, blank=True, validators=[MinValueValidator(Decimal("0"))]
    )
    # Weekly check-ins (insights/checkins.py): the last day (a Sunday) of the latest week the
    # daily cron has handled, written or skipped for having no transactions.
    last_checkin_date = models.DateField(null=True, blank=True, editable=False)
    # Monthly summaries (insights/summaries.py): the last day of the latest month the daily
    # cron has handled, written or skipped for having no transactions.
    last_summary_date = models.DateField(null=True, blank=True, editable=False)
    # The dashboard's getting-started checklist (users/onboarding.py): hidden once the user
    # dismisses it; Settings can bring it back.
    checklist_dismissed = models.BooleanField(default=False)

    class Meta:
        verbose_name = "settings"
        verbose_name_plural = "settings"
        constraints = [models.UniqueConstraint(fields=["user"], name="one_settings_row_per_user")]

    def __str__(self):
        return "Settings"


class AccountDeletion(models.Model):
    """The trace an account delete leaves (users/deletion.py): when it happened and how much
    was removed. Deliberately no email, user id or anything else about the person."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    deleted_at = models.DateTimeField(auto_now_add=True)
    # Every row removed: the user's data, sign-in records, lockout records and sessions.
    rows_deleted = models.PositiveIntegerField()
    # Plaid items revoked (or removed after Plaid refused) by this delete.
    plaid_items = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-deleted_at"]

    def __str__(self):
        return f"Account deleted {timezone.localdate(self.deleted_at):%Y-%m-%d}"
