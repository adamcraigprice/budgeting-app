from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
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


# An item whose last successful update from the bank is older than this is "not updating",
# even with no failure on record: Plaid normally updates transactions several times a day.
UPDATE_OVERDUE = timedelta(days=3)
# /item/get's products, each with its pair of PlaidItem fields: last success, last failure.
UPDATE_FIELDS = (
    ("transactions_updated_at", "transactions_update_failed_at"),
    ("investments_updated_at", "investments_update_failed_at"),
)


def not_updating():
    """A filter for items Plaid has stopped updating from the bank, for any product it has
    reported on: the last failed update is newer than the last successful one (or there's no
    success at all), or the last success was more than UPDATE_OVERDUE old when Plaid last
    answered /item/get. Counting from that answer, not from now, means an item the app itself
    has stopped syncing (keys no longer valid, the cron down) isn't blamed on Plaid. Items Plaid
    hasn't reported on yet never match."""
    overdue = F("update_status_checked_at") - UPDATE_OVERDUE
    condition = Q(pk__in=[])
    for succeeded, failed in UPDATE_FIELDS:
        condition |= (
            Q(**{f"{failed}__gt": F(succeeded)})
            | Q(**{f"{failed}__isnull": False, f"{succeeded}__isnull": True})
            | Q(**{f"{succeeded}__lt": overdue})
        )
    return condition


# How often a not-updating item's institution is looked up on /institutions/get_by_id, per
# user and institution, and how long an answer is shown for.
INSTITUTION_CHECK_EVERY = timedelta(days=1)
INSTITUTION_STATUS_SHOWN_FOR = timedelta(days=2)
# Plaid's transaction updates from a bank count as failing across Plaid when fewer than this
# share succeed, when Plaid calls them DEGRADED or DOWN, or the refresh interval is DELAYED or
# STOPPED. Sandbox's healthy test bank answers 0.86.
LOW_SUCCESS = Decimal("0.8")
BAD_INSTITUTION_STATUSES = {"DEGRADED", "DOWN"}
BAD_REFRESH_INTERVALS = {"DELAYED", "STOPPED"}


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
    # When Plaid last got data from the bank (succeeded) or tried and failed, per product, from
    # /item/get on each sync. Plaid keeps answering with cached data while updates fail, so
    # these are what show an item that has quietly stopped updating. Empty until Plaid says.
    transactions_updated_at = models.DateTimeField(null=True, blank=True)
    transactions_update_failed_at = models.DateTimeField(null=True, blank=True)
    investments_updated_at = models.DateTimeField(null=True, blank=True)
    investments_update_failed_at = models.DateTimeField(null=True, blank=True)
    # When /item/get last answered with those times. "Overdue" is measured from here, so an
    # item the app stopped syncing isn't reported as Plaid failing. Empty until it answers.
    update_status_checked_at = models.DateTimeField(null=True, blank=True)
    # How Plaid's transaction updates from this bank are going for everyone (from
    # /institutions/get_by_id), looked up at most once a day per user and institution while one
    # of the user's items there isn't updating, and saved on all of them. Empty until then.
    institution_checked_at = models.DateTimeField(null=True, blank=True)
    institution_update_success = models.DecimalField(
        max_digits=4, decimal_places=3, null=True, blank=True
    )
    institution_update_status = models.CharField(max_length=20, blank=True)
    institution_refresh_interval = models.CharField(max_length=20, blank=True)

    # A sync's own bookkeeping, changed by almost every sync: not worth a line in the change
    # log (core/services.py, update). `status` and what a sync adds still are.
    UNAUDITED_FIELDS = frozenset(
        {
            "transactions_cursor",
            "pagination_cursor",
            "last_synced_at",
            "sync_requested_at",
            "transactions_updated_at",
            "transactions_update_failed_at",
            "investments_updated_at",
            "investments_update_failed_at",
            "investments_synced_through",
            "update_status_checked_at",
            "institution_checked_at",
            "institution_update_success",
            "institution_update_status",
            "institution_refresh_interval",
        }
    )

    # For the "hasn't updated since" banner (imports/coverage.py, still_behind).
    behind_since = None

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

    @property
    def plaid_updated_at(self):
        """When Plaid last got new data from the bank: the transactions update, or the
        investments one for an item without transactions. None until Plaid has said."""
        return self.transactions_updated_at or self.investments_updated_at

    @property
    def is_not_updating(self):
        """The `not_updating()` filter's test, for one item already loaded."""
        return any(self._is_stuck(*fields) for fields in UPDATE_FIELDS)

    @property
    def investments_not_updating(self):
        return self._is_stuck("investments_updated_at", "investments_update_failed_at")

    def _is_stuck(self, succeeded_field, failed_field):
        succeeded, failed = getattr(self, succeeded_field), getattr(self, failed_field)
        if failed is not None and (succeeded is None or failed > succeeded):
            return True
        checked = self.update_status_checked_at
        if succeeded is None or checked is None:
            return False
        return succeeded < checked - UPDATE_OVERDUE

    @property
    def institution_failing(self):
        """Plaid reported, in the last INSTITUTION_STATUS_SHOWN_FOR, that its transaction
        updates from this bank are failing for everyone, not just this item."""
        checked = self.institution_checked_at
        if checked is None or checked < timezone.now() - INSTITUTION_STATUS_SHOWN_FOR:
            return False
        success = self.institution_update_success
        return (
            (success is not None and success < LOW_SUCCESS)
            or self.institution_update_status in BAD_INSTITUTION_STATUSES
            or self.institution_refresh_interval in BAD_REFRESH_INTERVALS
        )

    @property
    def institution_success_percent(self):
        """The share of Plaid's updates from this bank that succeed, as a whole percent."""
        success = self.institution_update_success
        return None if success is None else int(success * 100)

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
