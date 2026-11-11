import json
from pathlib import Path

SETTINGS = Path(__file__).resolve().parent.parent / ".claude" / "settings.json"


def commands():
    hooks = json.loads(SETTINGS.read_text())["hooks"]
    for blocks in hooks.values():
        for block in blocks:
            for hook in block["hooks"]:
                yield hook["command"]


def test_graphify_hooks_are_portable_and_never_fail_a_session():
    graphify = [command for command in commands() if "graphify" in command]
    assert len(graphify) >= 4  # rebuild at start, compact reset, search and read nudges
    for command in graphify:
        assert "$CLAUDE_PROJECT_DIR/.venv/bin/graphify" in command  # no machine-specific path
        assert command.startswith("[ -x ")  # does nothing when the tool isn't installed
        assert command.rstrip().endswith(("|| true", "; true"))


def test_graphify_is_pinned_for_dev_only():
    dev = (SETTINGS.parent.parent / "requirements-dev.txt").read_text()
    runtime = (SETTINGS.parent.parent / "requirements.txt").read_text()
    assert "graphifyy==" in dev and "graphifyy" not in runtime
