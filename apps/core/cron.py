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


def register(name, atomic=True):
    """Decorator: adds `func(user, budget)` to the daily jobs under `name`. A job runs in one
    transaction unless `atomic=False`: then it commits its own steps (a Plaid sync saves each
    page), so a run cut short keeps what it finished."""

    def decorator(func):
        if name in _JOBS and _JOBS[name] is not func:
            raise ValueError(f"A cron job named {name!r} is already registered.")
        func.cron_atomic = atomic
        _JOBS[name] = func
        return func

    return decorator


def jobs():
    return dict(_JOBS)


@dataclass
class RunResult:
    jobs: list
    users_done: int = 0
    users_left: int = 0
    failures: list = field(default_factory=list)  # (job name, user id)

    def as_dict(self):
        return {
            "jobs": self.jobs,
            "users_done": self.users_done,
            "users_left": self.users_left,
            "failures": len(self.failures),
        }


def run_daily(budget, registered=None):
    """Runs each job for each active user, one transaction per job (unless it was registered
    with `atomic=False`), until the budget runs out. A failing job is rolled back (or keeps the
    steps it committed) and logged by job name and user ID only, and the run goes on."""
    registered = jobs() if registered is None else registered
    result = RunResult(jobs=sorted(registered))
    users = list(get_user_model().objects.filter(is_active=True).order_by("pk"))
    for index, user in enumerate(users):
        if budget.expired():
            result.users_left = len(users) - index
            break
        for name, job in registered.items():
            try:
                atomic = getattr(job, "cron_atomic", True)
                with transaction.atomic() if atomic else nullcontext():
                    job(user, budget)
            except Exception:
                # No exception text: it could carry user data.
                logger.error("Cron job %s failed for user %s", name, user.pk)
                result.failures.append((name, user.pk))
        result.users_done += 1
    return result
