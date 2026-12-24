"""Generic audited writes for OwnedModels. App services (apps/<app>/services.py) wrap these with
their own rules; views, the AI apply step and the cron call app services, never model.save()."""

from django.core.exceptions import PermissionDenied
from django.db import transaction

from . import audit


def check_can_write(actor, owner):
    """A user (or the AI acting on their proposal) only ever writes their own data."""
    if actor.type == audit.AuditEvent.ActorType.SYSTEM:
        return
    if actor.user is None or owner is None or actor.user.pk != owner.pk:
        raise PermissionDenied("Cannot write another user's data.")


def create(actor, model, *, user=None, **fields):
    """Validates, saves and audits a new object owned by `user` (default: the acting user)."""
    owner = user or actor.user
    check_can_write(actor, owner)
    obj = model(user=owner, **fields)
    obj.full_clean()
    with transaction.atomic():
        obj.save()
        audit.record(actor, owner, "create", obj, audit.diff(obj, {}))
    return obj


def create_many(actor, owner, objects):
    """`create` for many new objects of one model (an import's rows), in a few queries however
    many they are: each is validated and gets its own event. What would take a query per object
    is up to the caller: the foreign keys are the owner's, and nothing breaks a unique constraint
    (the database still refuses it). `save()` and its signals don't run."""
    check_can_write(actor, owner)
    for obj in objects:
        obj.user = owner
        obj.full_clean(
            exclude=[field.name for field in obj._meta.concrete_fields if field.is_relation],
            validate_unique=False,
            validate_constraints=False,
        )
    if not objects:
        return []
    with transaction.atomic():
        created = type(objects[0])._default_manager.bulk_create(objects, batch_size=500)
        audit.record_many(actor, owner, "create", created)
    return created


def update(actor, obj, **fields):
    """Applies `fields`, validates and saves. Records an event only if something changed.

    The "before" values and the owner come from the stored row, not from `obj`: a bound ModelForm
    has already copied its data onto the instance by the time the view calls this. A model's
    `UNAUDITED_FIELDS` (a sync's bookkeeping) are saved like any other but don't make an event.
    """
    if {"user", "user_id"} & fields.keys():
        raise ValueError("An object's owner never changes.")
    with transaction.atomic():
        stored = type(obj)._default_manager.select_for_update().get(pk=obj.pk)
        check_can_write(actor, stored.user)
        for name, value in fields.items():
            setattr(obj, name, value)
        obj.user_id = stored.user_id
        changes = audit.diff(obj, audit.snapshot(stored))
        if not changes:
            return obj
        obj.full_clean()
        obj.save()
        quiet = getattr(obj, "UNAUDITED_FIELDS", frozenset())
        if told := {name: change for name, change in changes.items() if name not in quiet}:
            audit.record(actor, stored.user, "update", obj, told)
    return obj


def delete(actor, obj, *, action="delete", changes=None):
    """Deletes and audits. `action` and `changes` let an app say more (a Plaid item is "revoke"d,
    or deleted with a note that Plaid refused to revoke it)."""
    with transaction.atomic():
        stored = type(obj)._default_manager.select_for_update().get(pk=obj.pk)
        check_can_write(actor, stored.user)
        audit.record(actor, stored.user, action, stored, changes)
        stored.delete()


def delete_many(actor, owner, objects):
    """`delete` for a queryset of the owner's objects (an import's rows, undone), in a few
    queries however many they are: each gets its own event."""
    check_can_write(actor, owner)
    with transaction.atomic():
        objects = objects.filter(user=owner)
        audit.record_many(actor, owner, "delete", list(objects.select_for_update()))
        objects.delete()
