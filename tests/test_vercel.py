"""vercel.json, the pyproject build hook and scripts/vercel_build.py agree with the app: the cron
hits the real view once a day, the function can outlast the cron's time budget, only the
production branch deploys, and migrations run on production builds only, on the direct URL."""

import importlib.util
import json
import sqlite3
import subprocess
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace

from django.conf import settings
from django.urls import resolve

from apps.core.views import cron_daily

ROOT = Path(__file__).resolve().parent.parent
VERCEL = json.loads((ROOT / "vercel.json").read_text())
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text())

_spec = importlib.util.spec_from_file_location("vercel_build", ROOT / "scripts/vercel_build.py")
vercel_build = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vercel_build)


def test_the_one_cron_hits_the_daily_view_once_a_day():
    (cron,) = VERCEL["crons"]
    assert resolve(cron["path"]).func is cron_daily
    # Vercel's cron doesn't follow redirects, so the path must be the exact URL (trailing slash).
    assert cron["path"].endswith("/")
    minute, hour, *rest = cron["schedule"].split()
    # Hobby allows once a day only: a fixed minute and hour, every day.
    assert minute.isdigit() and hour.isdigit() and rest == ["*", "*", "*"]


def test_the_function_is_the_wsgi_entry_point_and_outlasts_the_cron_budget():
    module = settings.WSGI_APPLICATION.rsplit(".", 1)[0]
    key = module.replace(".", "/") + ".py"
    assert set(VERCEL["functions"]) == {key}
    assert (ROOT / key).exists()
    # Hobby's maximum. The cron stops itself at its budget, well before Vercel would.
    assert VERCEL["functions"][key]["maxDuration"] == 300
    assert settings.CRON_TIME_BUDGET_SECONDS <= 300 - 30


def test_test_code_stays_out_of_the_function_bundle():
    excluded = VERCEL["functions"]["config/wsgi.py"]["excludeFiles"]
    for pattern in ("tests/**", "apps/**/tests/**", "docs/**", ".claude/**"):
        assert pattern in excluded


def test_only_the_production_branch_deploys():
    # main gets no deployments: merging a task never deploys, only /ship moving `production` does.
    assert VERCEL["git"]["deploymentEnabled"] == {"**": False, "production": True}


def test_the_python_version_is_one_vercel_runs():
    assert (ROOT / ".python-version").read_text().strip() in {"3.12", "3.13", "3.14"}


def test_pyproject_points_vercel_at_the_build_script():
    assert PYPROJECT["tool"]["vercel"]["scripts"]["build"] == "python scripts/vercel_build.py"


def test_pyproject_lists_the_runtime_dependencies_vercel_installs():
    # Vercel installs from pyproject.toml when it has a [project] table (or even without one,
    # from nothing), so requirements.txt alone leaves the build and the function without Django.
    lines = (ROOT / "requirements.txt").read_text().splitlines()
    pinned = [line.strip() for line in lines if line.strip() and not line.startswith("#")]
    assert PYPROJECT["project"]["dependencies"] == pinned
    assert "build-system" not in PYPROJECT


class Recorder:
    def __init__(self, returncodes=()):
        self.calls = []
        self.returncodes = list(returncodes)

    def __call__(self, args, **kwargs):
        self.calls.append((args, kwargs))
        return SimpleNamespace(returncode=self.returncodes.pop(0) if self.returncodes else 0)


def test_a_preview_or_local_build_touches_no_database():
    for vercel_env in (None, "preview", "development"):
        run = Recorder()
        environ = {} if vercel_env is None else {"VERCEL_ENV": vercel_env}
        environ["DIRECT_DATABASE_URL"] = "postgres://direct.example/app"
        assert vercel_build.main(environ, run) == 0
        assert run.calls == []


def test_a_production_build_without_the_direct_url_fails(capsys):
    run = Recorder()
    assert vercel_build.main({"VERCEL_ENV": "production"}, run) == 1
    assert run.calls == []
    assert "DIRECT_DATABASE_URL" in capsys.readouterr().err


def test_a_production_build_migrates_then_creates_the_cache_table_on_the_direct_url():
    run = Recorder()
    environ = {
        "VERCEL_ENV": "production",
        "DATABASE_URL": "postgres://pooled.example/app",
        "DIRECT_DATABASE_URL": "postgres://direct.example/app",
    }
    assert vercel_build.main(environ, run) == 0
    assert [args[2:] for args, _ in run.calls] == [["migrate", "--noinput"], ["createcachetable"]]
    for args, kwargs in run.calls:
        assert args[:2] == [sys.executable, "manage.py"]
        assert kwargs["env"]["DATABASE_URL"] == "postgres://direct.example/app"
        assert kwargs["env"]["DJANGO_SETTINGS_MODULE"] == "config.settings.production"


def test_a_failed_migration_fails_the_build_and_stops():
    run = Recorder(returncodes=[3])
    environ = {"VERCEL_ENV": "production", "DIRECT_DATABASE_URL": "postgres://direct.example/app"}
    assert vercel_build.main(environ, run) == 3
    assert len(run.calls) == 1


def test_the_build_script_really_migrates_a_database(tmp_path):
    from tests.test_production_settings import PRODUCTION_ENV

    db = tmp_path / "direct.sqlite3"
    env = {
        **PRODUCTION_ENV,
        "VERCEL_ENV": "production",
        "DATABASE_URL": "sqlite://:memory:",
        "DIRECT_DATABASE_URL": f"sqlite:///{db}",
    }
    result = subprocess.run(
        [sys.executable, "scripts/vercel_build.py"], cwd=ROOT, env=env, capture_output=True,
        text=True, timeout=180, check=False,
    )  # fmt: skip
    assert result.returncode == 0, result.stdout + result.stderr
    tables = {name for (name,) in sqlite3.connect(db).execute("SELECT name FROM sqlite_master")}
    assert {"django_migrations", "django_cache", "users_user"} <= tables
