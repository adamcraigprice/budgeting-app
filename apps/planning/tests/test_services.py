import pytest
from django.core.exceptions import PermissionDenied

from apps.core.audit import Actor
from apps.core.models import AuditEvent
from apps.planning import services


def test_create_update_delete_are_audited_without_the_label(alice):
    actor = Actor.for_user(alice)
    income = services.create_income(actor, label="Secret job", amount="100")
    services.update_income(actor, income, amount="150")
    services.delete_income(actor, income)
    events = AuditEvent.objects.filter(user=alice).order_by("created_at")
    assert [e.action for e in events if "income" in e.object_type.lower()] == [
        "create",
        "update",
        "delete",
    ]
    assert "Secret job" not in str([e.changes for e in events])


def test_another_user_cannot_edit(alice, bob):
    expense = services.create_expense(Actor.for_user(alice), label="Rent", amount="5")
    with pytest.raises(PermissionDenied):
        services.update_expense(Actor.for_user(bob), expense, amount="1")


def test_tuition_writes_are_audited_and_owned(alice, bob):
    actor = Actor.for_user(alice)
    tuition = services.create_tuition(actor, year=2026, tuition="6000")
    services.update_tuition(actor, tuition, tuition="6500")
    with pytest.raises(PermissionDenied):
        services.update_tuition(Actor.for_user(bob), tuition, tuition="1")
    services.delete_tuition(actor, tuition)
    actions = [
        e.action
        for e in AuditEvent.objects.filter(user=alice).order_by("created_at")
        if "tuition" in e.object_type.lower()
    ]
    assert actions == ["create", "update", "delete"]
