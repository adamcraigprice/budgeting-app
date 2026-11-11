"""The change log page's wording: who made a change, what kind, to what, and the values.
Read-only; AuditEvents are written by core.audit."""

from dataclasses import dataclass

from django.apps import apps
from django.core.exceptions import FieldDoesNotExist
from django.utils.text import capfirst

from .models import AuditEvent

ACTOR_LABELS = {
    AuditEvent.ActorType.USER: "You",
    AuditEvent.ActorType.AI: "AI",
    AuditEvent.ActorType.SYSTEM: "Automatic",
}
ACTION_LABELS = {
    "create": "Added",
    "update": "Changed",
    "delete": "Deleted",
    "revoke": "Disconnected",
    "export": "Downloaded",
}
# The first of these in a created or deleted row's values names it in the list.
NAME_FIELDS = ("name", "merchant_name", "label", "title")
EMPTY = "–"


def actor_label(actor_type):
    return ACTOR_LABELS.get(actor_type, capfirst(actor_type))


def action_label(action):
    return ACTION_LABELS.get(action, capfirst(action.replace("_", " ")))


def _model(object_type):
    try:
        return apps.get_model(object_type)
    except (LookupError, ValueError):
        return None


def type_label(object_type):
    """ "transactions.merchantrule" as "Merchant rule"; a model that's gone keeps its raw name."""
    if object_type == "users.user":
        return "Your data"
    model = _model(object_type)
    return capfirst(model._meta.verbose_name) if model else object_type


def field_label(model, name):
    if model:
        try:
            return capfirst(model._meta.get_field(name).verbose_name)
        except FieldDoesNotExist:
            pass
    return capfirst(name.replace("_", " "))


def value_text(value):
    if value is None or value == "":
        return EMPTY
    if value is True:
        return "Yes"
    if value is False:
        return "No"
    return str(value)


@dataclass(frozen=True)
class Change:
    label: str
    old: str = EMPTY
    new: str = EMPTY
    hidden: bool = False  # an encrypted field: the log only knows that it changed


@dataclass(frozen=True)
class Entry:
    event: AuditEvent
    actor: str
    action: str
    type: str
    summary: str
    changes: list
    show_old: bool


def _changes(event, model):
    rows = []
    for name, change in event.changes.items():
        label = field_label(model, name)
        if not isinstance(change, dict):
            rows.append(Change(label, new=value_text(change)))
        elif "old" in change or "new" in change:
            rows.append(Change(label, value_text(change.get("old")), value_text(change.get("new"))))
        else:
            rows.append(Change(label, hidden=True))
    return rows


def _summary(event, changes):
    """An update lists what changed; anything else is named by its name-like value."""
    if event.action == "update":
        return ", ".join(change.label for change in changes)
    for name in NAME_FIELDS:
        change = event.changes.get(name)
        if isinstance(change, dict) and (change.get("new") or change.get("old")):
            return str(change.get("new") or change.get("old"))
    return ""


def present(event):
    model = _model(event.object_type)
    changes = _changes(event, model)
    return Entry(
        event=event,
        actor=actor_label(event.actor_type),
        action=action_label(event.action),
        type=type_label(event.object_type),
        summary=_summary(event, changes),
        changes=changes,
        show_old=any(change.old != EMPTY for change in changes),
    )
