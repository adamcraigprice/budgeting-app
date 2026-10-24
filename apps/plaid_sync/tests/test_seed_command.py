from io import StringIO

import pytest
from django.core.management import CommandError, call_command

from apps.plaid_sync.models import PlaidCredentials, Status

from .conftest import CLIENT_ID, NEW_SECRET, SECRET, make_credentials

pytestmark = pytest.mark.django_db


@pytest.fixture
def dev_env(monkeypatch, settings):
    settings.DEBUG = True
    monkeypatch.setenv("PLAID_ENV", "sandbox")
    monkeypatch.setenv("PLAID_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("PLAID_SECRET", SECRET)
    # LLM keys have their own tests (apps/ai/tests/test_seed_command.py).
    for name in (
        "GROQ_API_KEY",
        "CLOUDFLARE_ACCOUNT_ID",
        "CLOUDFLARE_API_TOKEN",
        "ANTHROPIC_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)


def seed(*args):
    out = StringIO()
    call_command("seed_dev_credentials", *args, stdout=out)
    return out.getvalue()


def test_refuses_without_debug(alice, dev_env, settings, fake_plaid):
    settings.DEBUG = False
    with pytest.raises(CommandError, match="only runs with DEBUG on"):
        seed("--email", alice.email)
    assert fake_plaid.validated == []


def test_saves_the_keys_as_the_users_own(alice, dev_env, fake_plaid):
    output = seed("--email", "ALICE@example.com")
    credentials = PlaidCredentials.objects.get(user=alice)
    assert (credentials.environment, credentials.client_id, credentials.secret) == (
        "sandbox",
        CLIENT_ID,
        SECRET,
    )
    assert credentials.status == Status.CONNECTED
    assert "Connected" in output and "…1234" in output
    assert CLIENT_ID not in output and SECRET not in output


def test_replaces_saved_keys(alice, dev_env, monkeypatch, fake_plaid):
    make_credentials(alice)
    monkeypatch.setenv("PLAID_SECRET", NEW_SECRET)
    seed("--email", alice.email)
    assert PlaidCredentials.objects.get(user=alice).secret == NEW_SECRET


def test_rejected_keys_fail(alice, dev_env, fake_plaid):
    fake_plaid.status = Status.INVALID
    with pytest.raises(CommandError, match="Plaid rejected"):
        seed("--email", alice.email)
    assert not PlaidCredentials.objects.exists()


@pytest.mark.parametrize("missing", ["PLAID_CLIENT_ID", "PLAID_SECRET"])
def test_missing_keys_fail(alice, dev_env, monkeypatch, missing):
    monkeypatch.delenv(missing)
    with pytest.raises(CommandError, match="Set both PLAID_CLIENT_ID and PLAID_SECRET"):
        seed("--email", alice.email)


def test_nothing_to_seed_fails(alice, dev_env, monkeypatch):
    monkeypatch.delenv("PLAID_CLIENT_ID")
    monkeypatch.delenv("PLAID_SECRET")
    with pytest.raises(CommandError, match="Nothing to seed"):
        seed("--email", alice.email)


def test_bad_environment_fails(alice, dev_env, monkeypatch):
    monkeypatch.setenv("PLAID_ENV", "development")
    with pytest.raises(CommandError, match="PLAID_ENV"):
        seed("--email", alice.email)


def test_unknown_user_fails(dev_env):
    with pytest.raises(CommandError, match="No user"):
        seed("--email", "nobody@example.com")
