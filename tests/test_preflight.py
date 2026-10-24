"""scripts/preflight.sh, run on a copy in a throwaway git repo.

No test touches the network or the real .env: provider keys are left unset,
except where a dead proxy makes the provider unreachable on purpose.
"""

import base64
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "preflight.sh"
SECRET = "s3cr3t-value-that-must-never-print"


def fernet_key() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode()


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "scripts").mkdir()
    shutil.copy(SCRIPT, tmp_path / "scripts" / "preflight.sh")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".gitignore").write_text(".env\n")
    return tmp_path


def base_env(**extra) -> dict:
    env = {
        "PATH": os.environ["PATH"],
        "HOME": os.environ.get("HOME", "/tmp"),
        "VIRTUAL_ENV": "/fake/venv",
        "DJANGO_SECRET_KEY": SECRET,
        "FIELD_ENCRYPTION_KEY": fernet_key(),
        "BLIND_INDEX_KEY": "b" * 32,
        "DATABASE_URL": "sqlite:///db.sqlite3",
    }
    env.update(extra)
    return {k: v for k, v in env.items() if v is not None}


def run(repo: Path, env: dict) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(repo / "scripts" / "preflight.sh")],
        env=env,
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )


def lines(result, status):
    return [ln for ln in result.stdout.splitlines() if ln.startswith(status)]


def test_environment_variables_without_env_file_pass(repo):
    result = run(repo, base_env())
    assert result.returncode == 0, result.stdout
    assert "SKIP  .env absent; using environment variables" in result.stdout
    assert not lines(result, "FAIL")
    assert SECRET not in result.stdout + result.stderr


def test_missing_required_variable_fails(repo):
    result = run(repo, base_env(DJANGO_SECRET_KEY=None))
    assert result.returncode == 1
    assert "FAIL  .env absent and not set in the environment: DJANGO_SECRET_KEY" in result.stdout
    assert "FAIL  DJANGO_SECRET_KEY is not set" in result.stdout


def test_short_blind_index_key_fails_without_printing_it(repo):
    result = run(repo, base_env(BLIND_INDEX_KEY="short-" + "z" * 10))
    assert result.returncode == 1
    assert "FAIL  BLIND_INDEX_KEY: shorter than 32 characters" in result.stdout
    assert "z" * 10 not in result.stdout + result.stderr


def test_invalid_fernet_key_fails_without_printing_it(repo):
    bad = "not-a-fernet-key"
    result = run(repo, base_env(FIELD_ENCRYPTION_KEY=f"{fernet_key()},{bad}"))
    assert result.returncode == 1
    assert "FAIL  FIELD_ENCRYPTION_KEY: key 2 of 2 is not a valid Fernet key" in result.stdout
    assert bad not in result.stdout + result.stderr


def test_rotated_fernet_keys_pass(repo):
    result = run(repo, base_env(FIELD_ENCRYPTION_KEY=f"{fernet_key()}, {fernet_key()}"))
    assert "PASS  FIELD_ENCRYPTION_KEY: 2 valid Fernet key(s)" in result.stdout


def test_env_file_is_loaded(repo):
    (repo / ".env").write_text(
        "# comment\n"
        f'export DJANGO_SECRET_KEY="{SECRET}"\n'
        f"FIELD_ENCRYPTION_KEY='{fernet_key()}'\n"
        "DATABASE_URL=sqlite:///db.sqlite3\n"
    )
    env = base_env(DJANGO_SECRET_KEY=None, FIELD_ENCRYPTION_KEY=None, DATABASE_URL=None)
    result = run(repo, env)
    assert result.returncode == 0, result.stdout
    assert "PASS  .env present and gitignored" in result.stdout
    assert "PASS  FIELD_ENCRYPTION_KEY: 1 valid Fernet key(s)" in result.stdout
    assert SECRET not in result.stdout + result.stderr


def test_environment_wins_over_env_file(repo):
    (repo / ".env").write_text("FIELD_ENCRYPTION_KEY=broken\n")
    result = run(repo, base_env())
    assert "PASS  FIELD_ENCRYPTION_KEY: 1 valid Fernet key(s)" in result.stdout


def test_env_file_not_gitignored_fails(repo):
    (repo / ".gitignore").write_text("")
    (repo / ".env").write_text("DATABASE_URL=sqlite:///db.sqlite3\n")
    result = run(repo, base_env())
    assert result.returncode == 1
    assert "FAIL  .env is not gitignored" in result.stdout


def test_unreachable_postgres_fails_without_printing_url(repo):
    url = f"postgres://app:{SECRET}@127.0.0.1:1/budget"
    result = run(repo, base_env(DATABASE_URL=url))
    assert result.returncode == 1
    assert "FAIL  Postgres not reachable at DATABASE_URL's host" in result.stdout
    assert SECRET not in result.stdout + result.stderr


def test_partly_configured_plaid_fails(repo):
    result = run(repo, base_env(PLAID_CLIENT_ID="abc"))
    assert result.returncode == 1
    assert "FAIL  Plaid partly configured, missing: PLAID_SECRET" in result.stdout


def test_unset_provider_keys_skip(repo):
    result = run(repo, base_env())
    for name in ("Plaid", "Groq", "Cloudflare", "Anthropic"):
        assert f"SKIP  {name} keys not set" in result.stdout


def test_unreachable_provider_skips_without_printing_key(repo):
    dead = "http://127.0.0.1:9"
    env = base_env(GROQ_API_KEY=SECRET, HTTPS_PROXY=dead, https_proxy=dead)
    result = run(repo, env)
    assert result.returncode == 0, result.stdout
    assert "SKIP  Groq unreachable, key not tested" in result.stdout
    assert SECRET not in result.stdout + result.stderr


def test_missing_venv_fails(repo):
    result = run(repo, base_env(VIRTUAL_ENV=None))
    assert "FAIL  no .venv: run bash scripts/setup_venv.sh" in result.stdout
