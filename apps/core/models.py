import uuid

from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models


class OwnedQuerySet(models.QuerySet):
    def for_user(self, user):
        """The only way views should start a query. Anonymous or missing users get nothing."""
        if user is None or not user.is_authenticated:
            return self.none()
        return self.filter(user=user)


class OwnedModel(models.Model):
    """Base for every user-owned model: UUID key, owner, timestamps, `objects.for_user()`."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = OwnedQuerySet.as_manager()

    class Meta:
        abstract = True


class AuditEvent(OwnedModel):
    """One write to a user's data, recorded by core.services. Encrypted and blind-index fields
    appear in `changes` by name only, never with values."""

    class ActorType(models.TextChoices):
        USER = "user"
        AI = "ai", "AI"
        SYSTEM = "system"

    actor_type = models.CharField(max_length=10, choices=ActorType.choices)
    action = models.CharField(max_length=64)
    object_type = models.CharField(max_length=100)
    object_id = models.CharField(max_length=64)
    # {field: {"old": value, "new": value}}, or {field: {"changed": true}} for sensitive fields.
    changes = models.JSONField(default=dict, blank=True, encoder=DjangoJSONEncoder)
    # The confirmed AI proposal behind an AI write (actor_type ai).
    proposal = models.ForeignKey(
        "ai.AIProposal",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_events",
    )

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "-created_at"])]

    def __str__(self):
        return f"{self.actor_type} {self.action} {self.object_type} {self.object_id}"


class ExchangeRate(models.Model):
    """The Bank of Canada's daily USD to CAD rate (business days only). Global, not user data:
    written only by `core.fx`, so it has no owner and no audit trail."""

    date = models.DateField(unique=True)
    rate = models.DecimalField(max_digits=10, decimal_places=6)  # CAD per USD
    source = models.CharField(max_length=10, default="boc")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["date"]

    def __str__(self):
        return f"{self.date} {self.rate}"
