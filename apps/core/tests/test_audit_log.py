"""The change log page: the user's own audit events, who made each, the proposal behind an AI
change, and the filters."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from django.urls import reverse

from apps.core import audit_log
from apps.core.audit import Actor
from apps.core.models import AuditEvent
from apps.transactions import services as transaction_services
from tests.test_cross_user_access import make_proposal

pytestmark = pytest.mark.django_db

URL = reverse("audit_log")
TORONTO = ZoneInfo("America/Toronto")


@pytest.fixture(autouse=True)
def _empty_logs(alice, bob):
    """A new user's starter categories are audited (by the system); these tests start empty."""
    AuditEvent.objects.all().delete()


def event(user, actor_type="user", action="create", object_type="transactions.category", **kw):
    created_at = kw.pop("created_at", None)
    made = AuditEvent.objects.create(
        user=user,
        actor_type=actor_type,
        action=action,
        object_type=object_type,
        object_id="1",
        **kw,
    )
    if created_at:
        AuditEvent.objects.filter(pk=made.pk).update(created_at=created_at)
    return made


def shown(response):
    return [entry.event for entry in response.context["entries"]]


def test_needs_a_sign_in(client):
    response = client.get(URL)
    assert response.status_code == 302
    assert response.url.startswith("/accounts/login/")


def test_lists_only_the_users_events_newest_first(client, alice, bob):
    old = event(alice, created_at=datetime(2026, 1, 5, 12, tzinfo=TORONTO))
    new = event(alice, created_at=datetime(2026, 3, 5, 12, tzinfo=TORONTO))
    event(bob, changes={"name": {"old": None, "new": "Bob's secret category"}})
    client.force_login(alice)
    response = client.get(URL)
    assert response.status_code == 200
    assert shown(response) == [new, old]
    assert "Bob's secret category" not in response.text


def test_a_real_change_shows_who_what_and_the_values(client, alice):
    category = transaction_services.create_category(
        Actor.for_user(alice), user=alice, name="Vinyl", kind="expense"
    )
    transaction_services.update_category(Actor.for_user(alice), category, name="Records")
    client.force_login(alice)
    response = client.get(URL)
    updated, created = response.context["entries"]
    assert (created.actor, created.action, created.type) == ("You", "Added", "Category")
    assert created.summary == "Vinyl"
    assert not created.show_old
    assert (updated.action, updated.summary, updated.show_old) == ("Changed", "Name", True)
    assert [(c.label, c.old, c.new) for c in updated.changes] == [("Name", "Vinyl", "Records")]
    assert "Vinyl" in response.text and "Records" in response.text


def test_an_ai_change_links_to_its_proposal(client, alice):
    proposal = make_proposal(alice)
    event(alice, actor_type="ai", object_type="planning.recurringexpense", proposal=proposal)
    client.force_login(alice)
    response = client.get(URL)
    assert reverse("ai_proposal", args=[proposal.pk]) in response.text
    assert client.get(reverse("ai_proposal", args=[proposal.pk])).status_code == 200


def test_an_ai_change_whose_proposal_is_gone_says_so(client, alice):
    proposal = make_proposal(alice)
    event(alice, actor_type="ai", proposal=proposal)
    proposal.bundle.delete()
    client.force_login(alice)
    response = client.get(URL)
    main = response.text.split("<main", 1)[1].split("</main>", 1)[0]
    assert "/ai/proposals/" not in main
    assert "has been deleted" in response.text


def test_encrypted_fields_show_only_that_they_changed(client, alice):
    event(
        alice, action="update", object_type="ai.llmcredential", changes={"key": {"changed": True}}
    )
    client.force_login(alice)
    response = client.get(URL)
    (entry,) = response.context["entries"]
    assert entry.changes[0].hidden
    assert "stored encrypted" in response.text


def test_filters_by_actor_action_and_type(client, alice):
    mine = event(alice)
    ai = event(alice, actor_type="ai", action="create", object_type="budgets.budget")
    system = event(alice, actor_type="system", action="update")
    client.force_login(alice)
    assert shown(client.get(URL, {"actor": "ai"})) == [ai]
    assert shown(client.get(URL, {"actor": "system"})) == [system]
    assert shown(client.get(URL, {"actor": "user"})) == [mine]
    assert shown(client.get(URL, {"action": "update"})) == [system]
    assert shown(client.get(URL, {"type": "budgets.budget"})) == [ai]
    assert shown(client.get(URL, {"actor": "ai", "action": "update"})) == []
    assert (
        "No changes match these filters"
        in client.get(URL, {"actor": "ai", "action": "update"}).text
    )


def test_date_filters_use_local_days(client, alice):
    # 23:30 Toronto on March 5 is already March 6 in UTC.
    late = event(alice, created_at=datetime(2026, 3, 5, 23, 30, tzinfo=TORONTO))
    next_day = event(alice, created_at=datetime(2026, 3, 6, 9, tzinfo=TORONTO))
    client.force_login(alice)
    assert shown(client.get(URL, {"start": "2026-03-05", "end": "2026-03-05"})) == [late]
    assert shown(client.get(URL, {"start": "2026-03-06"})) == [next_day]


def test_filter_choices_come_from_the_users_own_log(client, alice, bob):
    event(alice, action="export", object_type="users.user")
    event(bob, action="revoke", object_type="plaid_sync.plaiditem")
    client.force_login(alice)
    form = client.get(URL).context["filter_form"]
    assert form.fields["action"].choices == [("", "Any change"), ("export", "Downloaded")]
    assert form.fields["type"].choices == [("", "Everything"), ("users.user", "Your data")]


def test_a_bad_filter_shows_everything(client, alice):
    mine = event(alice)
    client.force_login(alice)
    response = client.get(URL, {"actor": "nobody", "start": "not-a-date"})
    assert response.status_code == 200
    assert shown(response) == [mine]


def test_pages_keep_the_filters(client, alice):
    for _ in range(51):
        event(alice, actor_type="system")
    event(alice)
    client.force_login(alice)
    response = client.get(URL, {"actor": "system"})
    assert len(shown(response)) == 50
    assert "?actor=system&amp;page=2" in response.text
    assert len(shown(client.get(URL, {"actor": "system", "page": 2}))) == 1


def test_the_log_is_read_only(client, alice):
    mine = event(alice)
    client.force_login(alice)
    assert client.post(URL, {"action": "delete"}).status_code == 405
    assert AuditEvent.objects.filter(pk=mine.pk).exists()


def test_labels_for_unknown_types_and_odd_changes(alice):
    entry = audit_log.present(
        event(
            alice,
            action="sync_started",
            object_type="gone.model",
            changes={"plaid_error": {"old": None, "new": "ITEM_NOT_FOUND"}, "flag": True},
        )
    )
    assert (entry.action, entry.type) == ("Sync started", "gone.model")
    assert [(c.label, c.new) for c in entry.changes] == [
        ("Plaid error", "ITEM_NOT_FOUND"),
        ("Flag", "Yes"),
    ]


def test_settings_and_your_data_link_to_the_log(client, alice):
    client.force_login(alice)
    assert URL in client.get(reverse("settings")).text
    assert URL in client.get(reverse("your_data")).text
