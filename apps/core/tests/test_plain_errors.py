"""The words for a number out of range or a text too long are the app's own (core.form_errors)."""

import pytest
from django import forms
from django.apps import apps
from django.urls import reverse

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    ("name", "field"),
    [
        ("budget_create", "amount"),
        ("fund_create", "target_amount"),
        ("goal_create", "target_amount"),
        ("income_create", "amount"),
        ("expense_create", "amount"),
    ],
)
def test_an_amount_below_zero(client, alice, name, field):
    client.force_login(alice)
    form = client.post(reverse(name), {field: "-5"}).context["form"]
    assert form.errors[field] == ["Enter an amount above zero."]


def test_other_limits(client, alice):
    client.force_login(alice)
    errors = (
        client.post(reverse("tuition_create"), {"year": "1999", "tuition": "-1"})
        .context["form"]
        .errors
    )
    assert errors["tuition"] == ["Enter zero or more."]
    assert ["Enter 2000 or more."] in errors.values()
    long = client.post(reverse("budget_create"), {"amount": "5.123"}).context["form"].errors
    assert long["amount"] == ["Use 2 decimal places or fewer."]


def test_every_form_field_in_the_app_has_them():
    """A form module loaded before CoreConfig.ready would keep Django's words."""
    import importlib

    checked = 0
    for config in apps.get_app_configs():
        if not config.name.startswith("apps."):
            continue
        try:
            module = importlib.import_module(f"{config.name}.forms")
        except ModuleNotFoundError:
            continue
        for form in vars(module).values():
            if isinstance(form, type) and issubclass(form, forms.BaseForm):
                for field in getattr(form, "base_fields", {}).values():
                    assert field.error_messages.get("min_value"), (form, field)
                    checked += 1
    assert checked > 50
