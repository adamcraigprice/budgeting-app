from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError

from apps.budgets import services
from apps.budgets.models import Budget
from apps.core.audit import Actor
from apps.core.models import AuditEvent
from apps.transactions import services as transaction_services


def test_create_update_delete_are_audited(alice, dining):
    actor = Actor.for_user(alice)
    budget = services.create_budget(actor, category=dining, amount=Decimal("250"), period="weekly")
    services.update_budget(actor, budget, amount=Decimal("300.00"))
    services.delete_budget(actor, budget)
    events = AuditEvent.objects.filter(object_type="budgets.budget").order_by("created_at")
    assert [e.action for e in events] == ["create", "update", "delete"]
    assert events[1].changes == {"amount": {"old": "250.00", "new": "300.00"}}
    assert not Budget.objects.exists()


def test_another_user_cannot_write(alice, bob, dining):
    budget = services.create_budget(Actor.for_user(alice), category=dining, amount=Decimal("1"))
    with pytest.raises(PermissionDenied):
        services.update_budget(Actor.for_user(bob), budget, amount=Decimal("2"))
    with pytest.raises(PermissionDenied):
        services.delete_budget(Actor.for_user(bob), budget)
    with pytest.raises(ValidationError):
        services.create_budget(Actor.for_user(bob), category=dining, amount=Decimal("1"))


def test_deleting_the_category_deletes_its_budget(alice, dining):
    actor = Actor.for_user(alice)
    services.create_budget(actor, category=dining, amount=Decimal("1"))
    transaction_services.delete_category(actor, dining)
    assert not Budget.objects.exists()
    assert AuditEvent.objects.filter(object_type="budgets.budget", action="delete").exists()


def test_a_budgeted_category_keeps_its_kind(alice, dining):
    actor = Actor.for_user(alice)
    services.create_budget(actor, category=dining, amount=Decimal("1"))
    with pytest.raises(ValidationError, match="has a budget"):
        transaction_services.update_category(actor, dining, kind="income")
