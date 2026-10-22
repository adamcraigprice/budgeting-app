#!/usr/bin/env bash
# Create .venv with uv if it's missing, and (re)install the requirements files
# whenever they change. Safe to run any number of times; the SessionStart hook
# in .claude/settings.json runs it at the start of every session.
#
# Exits 0 even when it can't finish, so a missing uv never breaks session start;
# scripts/preflight.sh is the gate that fails on a missing venv.

set -u
cd "$(dirname "$0")/.." || exit 0

VENV=.venv
STAMP="$VENV/.requirements.sha256"

if [ ! -x "$VENV/bin/python" ]; then
  if ! command -v uv >/dev/null 2>&1; then
    echo "setup_venv: uv not found; create the venv by hand (see CLAUDE.md Commands)"
    exit 0
  fi
  echo "setup_venv: creating $VENV with Python 3.13"
  uv venv --quiet --python 3.13 "$VENV" || { echo "setup_venv: uv venv failed"; exit 0; }
fi

reqs=()
for f in requirements.txt requirements-dev.txt; do
  [ -f "$f" ] && reqs+=("$f")
done
if [ ${#reqs[@]} -eq 0 ]; then
  echo "setup_venv: $VENV ready (no requirements files yet)"
  exit 0
fi

want=$(cat "${reqs[@]}" | sha256sum | cut -d' ' -f1)
if [ -f "$STAMP" ] && [ "$(cat "$STAMP")" = "$want" ]; then
  echo "setup_venv: $VENV up to date"
  exit 0
fi

# A uv-made venv has no pip until ensurepip runs.
if ! "$VENV/bin/python" -m pip --version >/dev/null 2>&1; then
  "$VENV/bin/python" -m ensurepip --upgrade >/dev/null || { echo "setup_venv: ensurepip failed"; exit 0; }
fi

args=()
for f in "${reqs[@]}"; do args+=(-r "$f"); done
echo "setup_venv: installing ${reqs[*]}"
if "$VENV/bin/python" -m pip install --quiet --disable-pip-version-check "${args[@]}"; then
  echo "$want" > "$STAMP"
  echo "setup_venv: $VENV ready"
else
  echo "setup_venv: pip install failed; rerun scripts/setup_venv.sh"
fi
exit 0
