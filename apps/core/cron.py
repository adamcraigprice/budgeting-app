"""The daily cron's job registry. An app registers `job(user, budget)` functions with `@register`
from its AppConfig.ready(); `run_daily` runs every job for each active user while the budget
lasts. Jobs write through services as `Actor.system()` and must be idempotent, because a user who
doesn't fit in today's budget is simply picked up by the next run."""

import logging
from contextlib import nullcontext
from dataclasses import dataclass, field

from django.contrib.auth import get_user_model
from django.db import transaction

logger = logging.getLogger(__name__)

_JOBS = {}
_GLOBAL_JOBS = {}


def register(name, atomic=True):
    """Decorator: adds `func(user, budget)` to the daily jobs under `name`. A job runs in one
    transaction unless `atomic=False`: then it commits its own steps (a Plaid sync saves each
    page), so a run cut short keeps what it finished."""

    def decorator(func):
        if name in _GLOBAL_JOBS or (name in _JOBS and _JOBS[name] is not func):
            raise ValueError(f"A cron job named {name!r} is already registered.")
        func.cron_atomic = atomic
        _JOBS[name] = func
        return func

    return decorator


def register_global(name, atomic=True):
    """Decorator: adds `func(budget)` to the jobs that run once per daily run, before any user,
    under the same transaction and logging rules as `register`. Names share one namespace."""

    def decorator(func):
        if name in _JOBS or (name in _GLOBAL_JOBS and _GLOBAL_JOBS[name] is not func):
            raise ValueError(f"A cron job named {name!r} is already registered.")
        func.cron_atomic = atomic
        _GLOBAL_JOBS[name] = func
        return func

    return decorator


def jobs():
    return dict(_JOBS)


def global_jobs():
    return dict(_GLOBAL_JOBS)


@dataclass
class RunResult:
    jobs: list
    users_done: int = 0
    users_left: int = 0
    failures: list = field(default_factory=list)  # (job name, user id or None for a global job)

    def as_dict(self):
        return {
            "jobs": self.jobs,
            "users_done": self.users_done,
            "users_left": self.users_left,
            "failures": len(self.failures),
        }


def _run(name, job, args, user, result):
    """One job in its own transaction (unless registered with `atomic=False`). A failure is
    rolled back (or keeps the steps it committed) and logged by job name and user ID only."""
    try:
        atomic = getattr(job, "cron_atomic", True)
        with transaction.atomic() if atomic else nullcontext():
            job(*args)
    except Exception:
        # No exception text: it could carry user data.
        if user is None:
            logger.error("Cron job %s failed", name)
        else:
            logger.error("Cron job %s failed for user %s", name, user.pk)
        result.failures.append((name, None if user is None else user.pk))


def run_daily(budget, registered=None, registered_global=None):
    """Runs each global job once, then each job for each active user, until the budget runs
    out; a failing job doesn't stop the run. Passing `registered` runs only the jobs given
    (globals only if `registered_global` is passed too)."""
    if registered is None:
        registered = jobs()
        registered_global = global_jobs() if registered_global is None else registered_global
    registered_global = registered_global or {}
    result = RunResult(jobs=sorted([*registered, *registered_global]))
    for name, job in registered_global.items():
        if budget.expired():
            break
        _run(name, job, (budget,), None, result)
    users = list(get_user_model().objects.filter(is_active=True).order_by("pk"))
    for index, user in enumerate(users):
        if budget.expired():
            result.users_left = len(users) - index
            break
        for name, job in registered.items():
            _run(name, job, (user, budget), user, result)
        result.users_done += 1
    return result
