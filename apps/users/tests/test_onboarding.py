"""Friend onboarding: the privacy note (public, on the invite page, linked from signup and
Settings) and the dashboard's getting-started checklist."""

import pytest
from django.core.exceptions import PermissionDenied
from django.urls import reverse

from apps.ai import data_rules
from apps.ai.models import AISettings
from apps.banking.models import Account
from apps.budgets.models import Budget
from apps.core.audit import Actor
from apps.core.models import AuditEvent
from apps.planning.models import IncomePeriod
from apps.transactions.models import Category, Transaction
from apps.users import onboarding, services

pytestmark = pytest.mark.django_db

# What the roadmap says the note must cover, as the page words it.
NOTE_FACTS = (
    "one key that the server holds",
    "could technically read your data, and your Plaid and AI keys too",
    "What's encrypted",
    "What the AI sees",
    "Export and delete",
    "Not encrypted",
)


def html(response):
    return response.content.decode()


def assert_is_the_note(page):
    from django.utils.html import escape

    for fact in NOTE_FACTS:
        assert fact in page, fact
    for line in (*data_rules.ALLOWED, *data_rules.NEVER, data_rules.NO_TRAINING):
        assert escape(line) in page, line


def test_privacy_note_is_public_and_complete(client):
    response = client.get(reverse("privacy"))
    assert response.status_code == 200
    page = html(response)
    assert_is_the_note(page)
    # Signed out, it doesn't link to pages that need a sign-in.
    assert reverse("your_data") not in page and reverse("ai_activity") not in page


def test_privacy_note_links_export_delete_and_the_change_log_when_signed_in(client, alice):
    client.force_login(alice)
    page = html(client.get(reverse("privacy")))
    assert_is_the_note(page)
    for name in ("your_data", "audit_log", "ai_activity", "settings"):
        assert f'href="{reverse(name)}"' in page, name


def test_invite_page_shows_the_note_before_signup(client):
    _, code = services.create_invite()
    response = client.get(f"/invite/{code}/")
    assert response.status_code == 200
    page = html(response)
    assert_is_the_note(page)
    assert f'href="{reverse("account_signup")}"' in page
    # The code is never echoed back into the page.
    assert code not in page


def test_signup_page_links_the_note(client):
    _, code = services.create_invite()
    client.get(f"/invite/{code}/")
    page = html(client.get(reverse("account_signup")))
    assert f'href="{reverse("privacy")}"' in page
    assert 'name="password1"' in page


def test_settings_and_your_data_link_the_note(client, alice):
    client.force_login(alice)
    for name in ("settings", "your_data"):
        assert f'href="{reverse("privacy")}"' in html(client.get(reverse(name))), name


def steps(user):
    return {step.key: step.done for step in onboarding.checklist(user).steps}


def test_checklist_starts_empty_and_follows_the_users_own_data(alice, bob):
    assert not any(steps(alice).values())
    checklist = onboarding.checklist(alice)
    assert checklist.visible and not checklist.complete and checklist.done_count == 0

    account = Account.objects.create(user=alice, name="Chequing", type="chequing")
    assert steps(alice)["accounts"] and not steps(alice)["transactions"]

    Transaction.objects.create(
        user=alice,
        account=account,
        date="2026-10-01",
        amount="-12.50",
        merchant_name="Pizza Nova",
        kind="expense",
    )
    IncomePeriod.objects.create(user=alice, label="Co-op", amount="3000.00")
    assert not onboarding.checklist(alice).complete
    category = Category.objects.create(user=alice, name="Food")
    Budget.objects.create(user=alice, category=category, amount="200.00")

    # The four core steps are done; the optional ones don't hold the checklist open.
    checklist = onboarding.checklist(alice)
    assert steps(alice) == {
        "accounts": True,
        "transactions": True,
        "income": True,
        "budget": True,
        "two_factor": False,
        "ai": False,
        "setup_chat": False,
    }
    assert checklist.complete and not checklist.visible and checklist.done_count == 4
    optional = [step.key for step in checklist.steps if step.optional]
    assert optional == ["two_factor", "ai", "setup_chat"]

    AISettings.objects.create(user=alice, enabled=True)
    assert steps(alice)["ai"]

    # None of it ticks anything for another user.
    assert not any(steps(bob).values())


def test_a_new_home_leads_with_a_statement_and_then_with_the_next_step(client, alice):
    client.force_login(alice)
    page = html(client.get(reverse("home")))
    assert "Welcome." in page and "$0.00 so far this month" not in page
    lead = page.split('class="card checklist"', 1)[1].split("<details>", 1)[0]
    assert f'class="button primary" href="{reverse("import_upload")}"' in lead
    assert "Plaid" not in lead and lead.count('class="button') == 1

    account = Account.objects.create(user=alice, name="Chequing", type="chequing")
    Transaction.objects.create(
        user=alice, account=account, date="2026-10-01", amount="-12.50", kind="expense"
    )
    page = html(client.get(reverse("home")))
    assert "Welcome." not in page and "2 of 7 done" in page
    lead = page.split('class="card checklist"', 1)[1].split("<details>", 1)[0]
    assert f'class="button primary" href="{reverse("income_create")}"' in lead
    assert reverse("import_upload") not in lead


def test_two_factor_step(alice):
    from allauth.mfa.models import Authenticator

    Authenticator.objects.create(user=alice, type=Authenticator.Type.TOTP, data={})
    assert steps(alice)["two_factor"]


def test_dismissing_is_audited_and_only_for_yourself(alice, bob):
    actor = Actor.for_user(alice)
    services.set_checklist_dismissed(actor, True)
    assert onboarding.checklist(alice).dismissed and not onboarding.checklist(alice).visible
    assert not onboarding.checklist(bob).dismissed
    services.set_checklist_dismissed(actor, False)
    assert onboarding.checklist(alice).visible
    events = AuditEvent.objects.filter(user=alice, object_type="users.usersettings")
    assert [e.action for e in events.order_by("created_at")] == ["create", "update"]
    with pytest.raises(PermissionDenied):
        services.set_checklist_dismissed(Actor.for_user(bob), True, user=alice)


def test_dashboard_shows_the_checklist_until_hidden(client, alice, bob):
    client.force_login(alice)
    page = html(client.get(reverse("home")))
    assert "Getting started" in page and "0 of 7 done" in page
    for name in ("plaid_guide", "account_create", "import_upload", "privacy", "ai_settings"):
        assert f'href="{reverse(name)}"' in page, name

    response = client.post(reverse("checklist_toggle"), {"checklist": "hide"}, follow=True)
    page = html(response)
    assert "Checklist hidden" in page and "Getting started" not in page
    assert not onboarding.checklist(bob).dismissed

    # Settings can bring it back.
    assert "Show it on Home again" in html(client.get(reverse("settings")))
    response = client.post(reverse("checklist_toggle"), {"checklist": "show"}, follow=True)
    assert "0 of 7 done" in html(response)


def test_dashboard_drops_the_checklist_once_the_core_steps_are_done(client, alice):
    account = Account.objects.create(user=alice, name="Chequing", type="chequing")
    Transaction.objects.create(
        user=alice,
        account=account,
        date="2026-10-01",
        amount="-12.50",
        merchant_name="Pizza Nova",
        kind="expense",
    )
    IncomePeriod.objects.create(user=alice, label="Co-op", amount="3000.00")
    Budget.objects.create(
        user=alice, category=Category.objects.create(user=alice, name="Food"), amount="200.00"
    )
    client.force_login(alice)
    assert "Getting started" not in html(client.get(reverse("home")))
    assert "finished the getting-started checklist" in html(client.get(reverse("settings")))


def test_checklist_toggle_is_post_only_and_needs_a_sign_in(client, alice):
    response = client.post(reverse("checklist_toggle"), {"checklist": "hide"})
    assert response.status_code == 302 and response.url.startswith("/accounts/login/")
    client.force_login(alice)
    assert client.get(reverse("checklist_toggle")).status_code == 405
