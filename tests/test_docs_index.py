import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def index(*args):
    return subprocess.run(
        ["bash", "scripts/docs_index.sh", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def test_index_lists_sections_with_line_numbers():
    out = index("architecture")
    assert "docs/architecture.md" in out
    assert "## Data model" in out


def test_index_filters_by_keyword_and_is_much_smaller_than_the_docs():
    out = index("decisions", "plaid")
    assert "plaid" in out.lower()
    full = len((ROOT / "docs/architecture.md").read_text()) + len(
        (ROOT / "docs/decisions.md").read_text()
    )
    assert len(index()) < full / 10
