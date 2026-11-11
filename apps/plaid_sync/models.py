from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.core.fields import EncryptedTextField
from apps.core.models import OwnedModel


class Environment(models.TextChoices):
    SANDBOX = "sandbox"
    PRODUCTION = "production"


class Status(models.TextChoices):
    CONNECTED = "connected"
    INVALID = "invalid"
    SANDBOX_ONLY = "sandbox_only", "Sandbox only"


class HoldingsStatus(models.TextChoices):
    UNKNOWN = "unknown", "Unknown"
    OK = "ok", "OK"
    # Plaid can't provide holdings for this item (e.g. CIBC doesn't offer Investments).
    UNAVAILABLE = "unavailable", "Unavailable"


class ItemStatus(models.TextChoices):
    OK = "ok", "OK"
    LOGIN_REQUIRED = "login_required", "Login required"
    PENDING_EXPIRATION = "pending_expiration", "Pending expiration"
    REVOKED = "revoked"
    ERROR = "error"


# Plaid's PENDING_EXPIRATION webhook comes 7 days ahead; items without webhooks get the same
# notice from their stored consent expiry.
EXPIRY_WARNING = timedelta(days=7)
# The statuses Link update mode can fix. `error` isn't one: Sync now usually clears it.
RECONNECT_STATUSES = {ItemStatus.LOGIN_REQUIRED, ItemStatus.PENDING_EXPIRATION, ItemStatus.REVOKED}


def needs_reconnect(now=None):
    """A filter for items the user should reconnect: a reconnect status, or consent that ends
    within EXPIRY_WARNING (or already has)."""
    soon = (now or timezone.now()) + EXPIRY_WARNING
    return Q(status__in=RECONNECT_STATUSES) | Q(consent_expires_at__lte=soon)


def hint(value):
    """The last 4 characters, the only part of a key the app ever shows."""
    return f"…{value[-4:]}" if value else ""


class PlaidCredentials(OwnedModel):
    """A user's own Plaid client_id and secret for one environment. Every Plaid call for that
    user's items is made with these; there is no global key. `status` is what Plaid said when
    the keys were last checked (`validated_at`)."""

    environment = models.CharField(max_length=10, choices=Environment.choices)
    client_id = EncryptedTextField()
    secret = EncryptedTextField()
    status = models.CharField(max_length=12, choices=Status.choices)
    validated_at = models.DateTimeField()

    class Meta:
        verbose_name_plural = "Plaid credentials"
        constraints = [
            models.UniqueConstraint(
                fields=["user", "environment"], name="one_plaid_credentials_per_environment"
            )
        ]

    def __str__(self):
        return f"Plaid {self.get_environment_display()} keys"

    @property
    def client_id_hint(self):
        return hint(self.client_id)

    @property
    def secret_hint(self):
        return hint(self.secret)


class PlaidItem(OwnedModel):
    """A linked institution (a Plaid Item) and its access token, made with `credentials`.
    Rotating to another client ID or deleting the credentials revokes them first. Its accounts
    are `banking.Account`s with `plaid_item` set; they outlive the item, unlinked."""

    # RESTRICT: credentials can't be deleted while items still hold live tokens (services revoke
    # them first), but deleting the user removes both.
    credentials = models.ForeignKey(
        PlaidCredentials, on_delete=models.RESTRICT, related_name="items"
    )
    item_id = models.CharField(max_length=100, unique=True)
    access_token = EncryptedTextField()
    institution_id = models.CharField(max_length=50, blank=True)
    institution_name = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=20, choices=ItemStatus.choices, default=ItemStatus.OK)
    # The products Plaid granted, e.g. ["transactions", "investments"].
    products = models.JSONField(default=list, blank=True)
    consent_expires_at = models.DateTimeField(null=True, blank=True)
    # /transactions/sync's cursor, saved after every page so a sync resumes where it stopped.
    transactions_cursor = models.TextField(blank=True)
    # The cursor a run of pages (has_more) started from. Plaid asks for the whole run to start
    # again from here when the data changes mid-run; re-applying pages is safe.
    pagination_cursor = models.TextField(blank=True)
    last_synced_at = models.DateTimeField(null=True, blank=True)
    # True from linking until a sync finishes; the sync task picks these up first.
    sync_pending = models.BooleanField(default=True)
    # The end of the last date range of investment transactions read in full; the next run
    # starts a week before it. Empty until the first full read (730 days).
    investments_synced_through = models.DateField(null=True, blank=True)
    # Whether Plaid provides holdings for this item, set by the investments sync.
    holdings_status = models.CharField(
        max_length=12, choices=HoldingsStatus.choices, default=HoldingsStatus.UNKNOWN
    )
    # When a webhook last said Plaid has new data. While set, the item is due for a sync; a
    # sync that catches up clears it.
    sync_requested_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["institution_name", "created_at"]

    def __str__(self):
        return self.institution_name or "Linked institution"

    @property
    def reconnect_reason(self):
        """Why the user should reconnect this item ("login_required", "revoked", "expired",
        "expiring"), or "" when nothing needs doing."""
        if self.status in (ItemStatus.LOGIN_REQUIRED, ItemStatus.REVOKED):
            return self.status
        now = timezone.now()
        expires = self.consent_expires_at
        if expires is not None and expires <= now:
            return "expired"
        if self.status == ItemStatus.PENDING_EXPIRATION or (
            expires is not None and expires <= now + EXPIRY_WARNING
        ):
            return "expiring"
        return ""

    def clean(self):
        if self.credentials_id and self.credentials.user_id != self.user_id:
            raise ValidationError("An item belongs to its credentials' owner.")


class WebhookEvent(OwnedModel):
    """A verified Plaid webhook for one of the user's items: its type and code, and Plaid's
    error code when it carried one. The body is never stored, and unverified webhooks never
    get this far. The daily cron purges events after 90 days."""

    item = models.ForeignKey(PlaidItem, on_delete=models.CASCADE, related_name="webhook_events")
    webhook_type = models.CharField(max_length=50)
    webhook_code = models.CharField(max_length=50)
    error_code = models.CharField(max_length=100, blank=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.webhook_type} {self.webhook_code}"

    def clean(self):
        if self.item_id and self.item.user_id != self.user_id:
            raise ValidationError("A webhook event belongs to its item's owner.")
