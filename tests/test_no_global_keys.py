"""No app code or settings read the dev-only Plaid or LLM keys: every Plaid and LLM call uses the
owning user's own encrypted keys (decisions.md, "Enforcing no global keys"). Only
scripts/preflight.sh and the DEBUG-only seed_dev_credentials command may name them."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# The dev-only keys, plus the variables the provider SDKs would fall back to on their own.
KEY_NAMES = re.compile(
    r"\b(PLAID_[A-Z_]+|GROQ_API_KEY|CLOUDFLARE_[A-Z_]+|ANTHROPIC_(?:API_KEY|AUTH_TOKEN|BASE_URL)"
    r"|OPENCODE_API_KEY"
    r"|OPENAI_(?:API_KEY|BASE_URL|ORG_ID|PROJECT_ID))\b"
)
ENVIRONMENT_READS = re.compile(r"\bos\.(environ|getenv)\b|\bgetenv\(")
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


def test_no_app_code_reads_the_environment():
    """Only settings (config/, through django-environ) and the seed command read environment
    variables, so no app module can pick up a key under a name built at runtime."""
    offenders = [
        str(path.relative_to(ROOT))
        for path in app_code()
        if path.is_relative_to(ROOT / "apps") and ENVIRONMENT_READS.search(path.read_text())
    ]
    assert offenders == []


def test_the_check_sees_the_names_it_guards():
    # The seed command reads the Plaid and LLM variables, so the pattern must find them there.
    source = SEED_COMMAND.read_text()
    found = set(KEY_NAMES.findall(source))
    assert {"PLAID_ENV", "PLAID_CLIENT_ID", "PLAID_SECRET"} <= found
    assert {
        "GROQ_API_KEY",
        "CLOUDFLARE_ACCOUNT_ID",
        "CLOUDFLARE_API_TOKEN",
        "ANTHROPIC_API_KEY",
        "OPENCODE_API_KEY",
    } <= found
    assert ENVIRONMENT_READS.search(source)
    assert KEY_NAMES.search("os.environ.get('OPENAI_API_KEY')")
    assert SEED_COMMAND not in set(app_code())
    assert ROOT / "config/settings/base.py" in set(app_code())
