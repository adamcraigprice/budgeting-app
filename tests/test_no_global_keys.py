"""No app code or settings read the dev-only Plaid or LLM keys: every Plaid and LLM call uses the
owning user's own encrypted keys (decisions.md, "Enforcing no global keys"). Only
scripts/preflight.sh and the DEBUG-only seed_dev_credentials command may name them."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KEY_NAMES = re.compile(r"\b(PLAID_[A-Z_]+|GROQ_API_KEY|CLOUDFLARE_[A-Z_]+|ANTHROPIC_API_KEY)\b")
SEED_COMMAND = ROOT / "apps/plaid_sync/management/commands/seed_dev_credentials.py"


def app_code():
    """Every Python file under apps/ and config/, except tests (they set fake values) and the
    seed command."""
    for folder in ("apps", "config"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            if "tests" in path.relative_to(ROOT).parts or path == SEED_COMMAND:
                continue
            yield path


def test_no_app_code_or_settings_name_the_dev_keys():
    offenders = [
        f"{path.relative_to(ROOT)}: {match.group(0)}"
        for path in app_code()
        for match in KEY_NAMES.finditer(path.read_text())
    ]
    assert offenders == []


def test_the_check_sees_the_names_it_guards():
    # The seed command reads the Plaid variables, so the pattern must find them there.
    found = set(KEY_NAMES.findall(SEED_COMMAND.read_text()))
    assert {"PLAID_ENV", "PLAID_CLIENT_ID", "PLAID_SECRET"} <= found
    assert SEED_COMMAND not in set(app_code())
    assert ROOT / "config/settings/base.py" in set(app_code())
