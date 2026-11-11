#!/usr/bin/env bash
# Prints a line-numbered index of docs/architecture.md and docs/decisions.md so a session can read
# only the sections it needs (Read with offset and limit) instead of the whole file.
# Usage: bash scripts/docs_index.sh [architecture|decisions] [keyword]
set -euo pipefail
cd "$(dirname "$0")/.."
which="${1:-all}"
keyword="${2:-}"

filter() { if [ -n "$keyword" ]; then grep -i -- "$keyword" || true; else cat; fi; }

if [ "$which" = all ] || [ "$which" = architecture ]; then
  echo "== docs/architecture.md (line: section or top-level bullet)"
  grep -n -E '^## |^- \*\*[^*]+\*\*' docs/architecture.md | cut -c1-110 | filter
fi
if [ "$which" = all ] || [ "$which" = decisions ]; then
  echo "== docs/decisions.md (line: dated decision)"
  grep -n -E '^## ' docs/decisions.md | cut -c1-130 | filter
fi
