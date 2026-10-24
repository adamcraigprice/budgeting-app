"""The /cron/daily/ endpoint, the job registry and TimeBudget. /ship relies on the rejection tests:
nothing runs without `Authorization: Bearer <CRON_SECRET>`, and nothing at all while it's unset."""

import pytest
from django.test import override_settings
from django.urls import reverse

from apps.core import cron
from apps.core.timebudget import TimeBudget
from apps.users.models import User

SECRET = "cron-test-secret-0123456789abcdef"


class FakeClock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


@pytest.fixture
def calls(monkeypatch):
    """Replaces the registered jobs with one that records the users it ran for (and no global
    jobs)."""
    seen = []
    monkeypatch.setattr(cron, "_JOBS", {"record": lambda user, budget: seen.append(user.email)})
    monkeypatch.setattr(cron, "_GLOBAL_JOBS", {})
    return seen


def get_cron(client, authorization=None):
    headers = {} if authorization is None else {"Authorization": authorization}
    return client.get(reverse("cron_daily"), headers=headers)


# --- Rejection ---


@pytest.mark.django_db
@override_settings(CRON_SECRET=SECRET)
@pytest.mark.parametrize(
    "authorization",
    [None, "", "Bearer", "Bearer ", "Bearer wrong-secret", f"Basic {SECRET}", f"bearer {SECRET}",
     SECRET, f"Bearer {SECRET} ", f"Bearer {SECRET}x"],
)  # fmt: skip
def test_rejects_requests_without_the_secret(client, alice, calls, authorization):
    response = get_cron(client, authorization)
    assert response.status_code == 401
    assert response.content == b""
    assert calls == []


@pytest.mark.django_db
@override_settings(CRON_SECRET="")
@pytest.mark.parametrize("authorization", [None, "", "Bearer", "Bearer "])
def test_rejects_every_request_when_the_secret_is_unset(client, alice, calls, authorization):
    assert get_cron(client, authorization).status_code == 401
    assert calls == []


@pytest.mark.django_db
def test_test_settings_leave_the_secret_unset(client, alice, calls):
    # A CRON_SECRET in the environment must not open the endpoint in tests.
    assert get_cron(client, "Bearer ").status_code == 401
    assert calls == []


@pytest.mark.django_db
@override_settings(CRON_SECRET=SECRET)
def test_rejects_a_post_even_with_the_secret(client, alice, calls):
    response = client.post(reverse("cron_daily"), headers={"Authorization": f"Bearer {SECRET}"})
    assert response.status_code == 405
    assert calls == []


@pytest.mark.django_db
@override_settings(CRON_SECRET=SECRET)
def test_a_signed_in_user_without_the_secret_is_rejected(client, alice, calls):
    client.force_login(alice)
    assert get_cron(client).status_code == 401
    assert calls == []


# --- Accepted ---


@pytest.mark.django_db
@override_settings(CRON_SECRET=SECRET)
def test_runs_the_jobs_with_the_secret_and_answers_with_counts(client, alice, bob, calls):
    response = get_cron(client, f"Bearer {SECRET}")
    assert response.status_code == 200
    assert response.json() == {"jobs": ["record"], "users_done": 2, "users_left": 0, "failures": 0}
    assert sorted(calls) == ["alice@example.com", "bob@example.com"]


def test_the_imports_purge_job_is_registered():
    assert "purge_stale_imports" in cron.jobs()


def test_the_plaid_sync_job_is_registered_outside_a_transaction():
    job = cron.jobs()["plaid_sync"]
    assert job.cron_atomic is False
    assert cron.jobs()["purge_stale_imports"].cron_atomic is True


def test_registering_a_second_job_under_a_taken_name_fails(monkeypatch):
    monkeypatch.setattr(cron, "_JOBS", {})
    cron.register("job")(lambda user, budget: None)
    with pytest.raises(ValueError):
        cron.register("job")(lambda user, budget: None)


# --- run_daily ---


@pytest.mark.django_db
def test_skips_inactive_users(alice, bob, calls):
    User.objects.filter(pk=bob.pk).update(is_active=False)
    result = cron.run_daily(TimeBudget(60))
    assert calls == ["alice@example.com"]
    assert (result.users_done, result.users_left) == (1, 0)


@pytest.mark.django_db
def test_stops_when_the_budget_runs_out_and_counts_users_left(alice, bob):
    clock = FakeClock()
    budget = TimeBudget(10, clock=clock)
    seen = []

    def slow_job(user, budget):
        seen.append(user.pk)
        clock.now += 11

    result = cron.run_daily(budget, {"slow": slow_job})
    assert len(seen) == 1
    assert (result.users_done, result.users_left) == (1, 1)


@pytest.mark.django_db
def test_an_expired_budget_runs_nothing(alice, calls):
    clock = FakeClock()
    budget = TimeBudget(5, clock=clock)
    clock.now += 5
    result = cron.run_daily(budget)
    assert calls == []
    assert (result.users_done, result.users_left) == (0, 1)


@pytest.mark.django_db
def test_a_failing_job_is_rolled_back_and_the_run_goes_on(alice, bob, caplog):
    seen = []

    def failing(user, budget):
        User.objects.filter(pk=user.pk).update(is_staff=True)
        raise RuntimeError("secret detail alice@example.com")

    result = cron.run_daily(
        TimeBudget(60), {"failing": failing, "record": lambda u, b: seen.append(u.pk)}
    )
    assert sorted(seen) == sorted([alice.pk, bob.pk])
    assert result.users_done == 2
    assert sorted(result.failures) == sorted([("failing", alice.pk), ("failing", bob.pk)])
    assert result.as_dict()["failures"] == 2
    assert not User.objects.filter(is_staff=True).exists()
    # The log names the job and user ID, never the exception's text.
    assert "secret detail" not in caplog.text
    assert "alice@example.com" not in caplog.text
    assert f"Cron job failing failed for user {alice.pk}" in caplog.text


@pytest.mark.django_db
def test_a_failing_non_atomic_job_keeps_what_it_committed(alice, monkeypatch, caplog):
    monkeypatch.setattr(cron, "_JOBS", {})
    monkeypatch.setattr(cron, "_GLOBAL_JOBS", {})

    @cron.register("steps", atomic=False)
    def steps(user, budget):
        User.objects.filter(pk=user.pk).update(is_staff=True)  # a step already committed
        raise RuntimeError("later step failed")

    result = cron.run_daily(TimeBudget(60))
    assert result.failures == [("steps", alice.pk)]
    assert User.objects.get(pk=alice.pk).is_staff
    assert "later step failed" not in caplog.text


# --- Global jobs ---


@pytest.fixture
def empty_registry(monkeypatch):
    monkeypatch.setattr(cron, "_JOBS", {})
    monkeypatch.setattr(cron, "_GLOBAL_JOBS", {})


def test_a_name_is_taken_across_both_registries(empty_registry):
    cron.register("job")(lambda user, budget: None)
    with pytest.raises(ValueError):
        cron.register_global("job")(lambda budget: None)
    cron.register_global("shared")(lambda budget: None)
    with pytest.raises(ValueError):
        cron.register("shared")(lambda user, budget: None)
    with pytest.raises(ValueError):
        cron.register_global("shared")(lambda budget: None)


@pytest.mark.django_db
def test_global_jobs_run_once_before_the_users(alice, bob, empty_registry):
    order = []
    cron.register_global("rates")(lambda budget: order.append("rates"))
    cron.register("per_user")(lambda user, budget: order.append(user.email))
    result = cron.run_daily(TimeBudget(60))
    assert order[0] == "rates" and order.count("rates") == 1
    assert sorted(order[1:]) == ["alice@example.com", "bob@example.com"]
    assert result.jobs == ["per_user", "rates"]
    assert result.users_done == 2


@pytest.mark.django_db
def test_a_failing_global_job_is_rolled_back_and_the_users_still_run(alice, empty_registry, caplog):
    seen = []

    @cron.register_global("rates")
    def rates(budget):
        User.objects.filter(pk=alice.pk).update(is_staff=True)
        raise RuntimeError("secret detail")

    cron.register("per_user")(lambda user, budget: seen.append(user.pk))
    result = cron.run_daily(TimeBudget(60))
    assert result.failures == [("rates", None)]
    assert result.as_dict()["failures"] == 1
    assert seen == [alice.pk]
    assert not User.objects.get(pk=alice.pk).is_staff
    assert "secret detail" not in caplog.text


@pytest.mark.django_db
def test_an_expired_budget_runs_no_global_job(alice, empty_registry):
    clock = FakeClock()
    budget = TimeBudget(5, clock=clock)
    clock.now += 5
    ran = []
    cron.register_global("rates")(lambda budget: ran.append(1))
    cron.run_daily(budget)
    assert ran == []


@pytest.mark.django_db
def test_passing_jobs_runs_only_those(alice, empty_registry):
    ran = []
    cron.register_global("rates")(lambda budget: ran.append("rates"))
    cron.run_daily(TimeBudget(60), {"mine": lambda user, budget: ran.append("mine")})
    assert ran == ["mine"]


# --- TimeBudget ---


def test_time_budget_counts_down_and_expires():
    clock = FakeClock()
    budget = TimeBudget(30, clock=clock)
    assert budget.remaining() == 30
    assert not budget.expired()
    clock.now += 12.5
    assert budget.elapsed() == 12.5
    assert budget.remaining() == 17.5
    clock.now += 20
    assert budget.remaining() == 0
    assert budget.expired()


def test_time_budget_uses_a_monotonic_clock_by_default():
    budget = TimeBudget(60)
    assert 59 < budget.remaining() <= 60
