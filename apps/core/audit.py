"""Who made a change, and the AuditEvent that records it. Services call these; views never do."""

from dataclasses import dataclass

from .fields import BlindIndexField, EncryptedTextField
from .models import AuditEvent

SENSITIVE_FIELDS = (EncryptedTextField, BlindIndexField)


@dataclass(frozen=True)
class Actor:
    """The user, the AI (applying a proposal the user confirmed) or the system (cron,
    webhooks)."""

    type: str
    user: object = None
    proposal: object = None

    @classmethod
    def for_user(cls, user):
        return cls(AuditEvent.ActorType.USER, user)

    @classmethod
    def ai(cls, user, proposal):
        """The AI writing `user`'s data, only ever by applying `proposal` once they confirm it."""
        return cls(AuditEvent.ActorType.AI, user, proposal)

    @classmethod
    def system(cls):
        return cls(AuditEvent.ActorType.SYSTEM)


def audited_fields(obj):
    """Concrete fields worth recording; the key, owner and timestamps are on the event itself."""
    skip = {"id", "user", "created_at", "updated_at"}
    return [f for f in obj._meta.concrete_fields if f.name not in skip]


def snapshot(obj):
    return {f.name: getattr(obj, f.attname) for f in audited_fields(obj)}


def diff(obj, before):
    """Changed fields as {name: {"old", "new"}}; sensitive fields only say that they changed."""
    changes = {}
    for field in audited_fields(obj):
        old, new = before.get(field.name), getattr(obj, field.attname)
        # On create `before` is empty, so blank fields aren't worth a line.
        if old == new or (old is None and new == ""):
            continue
        if isinstance(field, SENSITIVE_FIELDS):
            changes[field.name] = {"changed": True}
        else:
            changes[field.name] = {"old": old, "new": new}
    return changes


def record_many(actor, owner, action, objects):
    """`record` for many objects in one insert: each gets its own event with its full diff
    (a bulk import's rows, saved together)."""
    return AuditEvent.objects.bulk_create(
        [
            AuditEvent(
                user=owner,
                actor_type=actor.type,
                action=action,
                object_type=obj._meta.label_lower,
                object_id=str(obj.pk),
                changes=diff(obj, {}) if action == "create" else {},
                proposal=actor.proposal,
            )
            for obj in objects
        ],
        batch_size=500,
    )


def record(actor, owner, action, obj, changes=None):
    return AuditEvent.objects.create(
        user=owner,
        actor_type=actor.type,
        action=action,
        object_type=obj._meta.label_lower,
        object_id=str(obj.pk),
        changes=changes or {},
        proposal=actor.proposal,
    )
