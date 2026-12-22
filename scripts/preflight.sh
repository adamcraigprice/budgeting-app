#!/usr/bin/env bash
# Preflight gate: run before every /build and /ship.
# Prints PASS, FAIL or SKIP per check and exits non-zero if anything FAILs.
# It never prints a secret value: secrets reach python through the environment
# and curl through a config on stdin, never through command-line arguments.
#
# Config comes from .env when it exists (parsed as KEY=VALUE lines, never
# executed), otherwise from environment variables (cloud sessions, Vercel).
# Variables already set in the environment win over .env.

set -u
cd "$(dirname "$0")/.." || exit 1

fails=0
pass() { printf 'PASS  %s\n' "$1"; }
fail() { printf 'FAIL  %s\n' "$1"; fails=$((fails + 1)); }
skip() { printf 'SKIP  %s\n' "$1"; }

PY=python3
[ -x .venv/bin/python ] && PY=.venv/bin/python

# --- Python and venv ---------------------------------------------------------

if pyver=$("$PY" -c 'import sys; print("%d.%d" % sys.version_info[:2]); sys.exit(sys.version_info < (3, 12))' 2>/dev/null); then
  pass "Python $pyver ($PY)"
else
  fail "Python 3.12+ required (found ${pyver:-none} at $PY)"
fi

if [ -x .venv/bin/python ] || [ -n "${VIRTUAL_ENV:-}" ]; then
  pass "virtualenv present"
else
  fail "no .venv: run bash scripts/setup_venv.sh"
fi

# --- .env or environment variables -------------------------------------------

load_env_file() {
  local line key value
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line#"${line%%[![:space:]]*}"}"
    case "$line" in '' | '#'*) continue ;; esac
    line="${line#export }"
    key="${line%%=*}"
    [ "$key" = "$line" ] && continue
    [[ "$key" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || continue
    value="${line#*=}"
    if [[ "$value" =~ ^\"(.*)\"$ ]] || [[ "$value" =~ ^\'(.*)\'$ ]]; then
      value="${BASH_REMATCH[1]}"
    fi
    [ -z "${!key+x}" ] && export "$key=$value"
  done < .env
}

REQUIRED=(DJANGO_SECRET_KEY FIELD_ENCRYPTION_KEY BLIND_INDEX_KEY DATABASE_URL)
missing_required() {
  local v out=()
  for v in "${REQUIRED[@]}"; do [ -n "${!v:-}" ] || out+=("$v"); done
  echo "${out[*]:-}"
}

if [ -f .env ]; then
  if git check-ignore -q .env 2>/dev/null; then
    pass ".env present and gitignored"
  else
    fail ".env is not gitignored"
  fi
  load_env_file
else
  missing=$(missing_required)
  if [ -z "$missing" ]; then
    skip ".env absent; using environment variables"
  else
    fail ".env absent and not set in the environment: $missing"
  fi
fi

for v in "${REQUIRED[@]}"; do
  if [ -n "${!v:-}" ]; then pass "$v is set"; else fail "$v is not set"; fi
done

if [ -n "${FIELD_ENCRYPTION_KEY:-}" ]; then
  if msg=$("$PY" - <<'EOF'
import base64, binascii, os, sys
keys = [k.strip() for k in os.environ["FIELD_ENCRYPTION_KEY"].split(",")]
for i, k in enumerate(keys, 1):
    try:
        ok = len(base64.urlsafe_b64decode(k.encode("ascii"))) == 32
    except (binascii.Error, ValueError, UnicodeEncodeError):
        ok = False
    if not ok:
        print(f"key {i} of {len(keys)} is not a valid Fernet key")
        sys.exit(1)
print(f"{len(keys)} valid Fernet key(s)")
EOF
  ); then
    pass "FIELD_ENCRYPTION_KEY: $msg"
  else
    fail "FIELD_ENCRYPTION_KEY: $msg"
  fi
fi

if [ -n "${BLIND_INDEX_KEY:-}" ]; then
  if [ "${#BLIND_INDEX_KEY}" -ge 32 ]; then
    pass "BLIND_INDEX_KEY: at least 32 characters"
  else
    fail "BLIND_INDEX_KEY: shorter than 32 characters"
  fi
fi

# --- Database ----------------------------------------------------------------

if [ -n "${DATABASE_URL:-}" ]; then
  db=$("$PY" - <<'EOF'
import os, socket
from urllib.parse import urlsplit
u = urlsplit(os.environ["DATABASE_URL"])
scheme = u.scheme.split("+")[0]
if scheme == "sqlite":
    print("sqlite")
elif scheme in ("postgres", "postgresql", "pgsql"):
    try:
        socket.create_connection((u.hostname, u.port or 5432), timeout=5).close()
        print("pg-ok")
    except OSError:
        print("pg-down")
else:
    print("unknown")
EOF
  )
  case "$db" in
    sqlite) skip "Postgres reachability (DATABASE_URL is SQLite)" ;;
    pg-ok) pass "Postgres reachable" ;;
    pg-down) fail "Postgres not reachable at DATABASE_URL's host" ;;
    *) fail "DATABASE_URL has an unsupported scheme" ;;
  esac
fi

# --- Plaid and LLM keys ------------------------------------------------------

# check_api NAME: reads a curl config on stdin and reports the HTTP result.
check_api() {
  local name="$1" code
  code=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 15 -K - 2>/dev/null)
  case "$code" in
    200) pass "$name key valid" ;;
    000 | '') skip "$name unreachable, key not tested" ;;
    400 | 401 | 403) fail "$name key rejected (HTTP $code)" ;;
    *) fail "$name check returned HTTP $code" ;;
  esac
}

# curl_config KIND: builds the curl config for a provider from the environment.
curl_config() {
  KIND="$1" "$PY" - <<'EOF'
import json, os
e = os.environ
q = lambda s: '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'
kind = e["KIND"]
lines = []
if kind == "plaid":
    host = "production" if e.get("PLAID_ENV", "sandbox") == "production" else "sandbox"
    body = {"client_id": e["PLAID_CLIENT_ID"], "secret": e["PLAID_SECRET"],
            "count": 1, "offset": 0, "country_codes": ["CA"]}
    lines += [f"url = {q(f'https://{host}.plaid.com/institutions/get')}",
              'header = "Content-Type: application/json"',
              f"data = {q(json.dumps(body))}"]
elif kind == "groq":
    lines += ['url = "https://api.groq.com/openai/v1/models"',
              f"header = {q('Authorization: Bearer ' + e['GROQ_API_KEY'])}"]
elif kind == "cloudflare":
    url = f"https://api.cloudflare.com/client/v4/accounts/{e['CLOUDFLARE_ACCOUNT_ID']}/ai/models/search?per_page=1"
    lines += [f"url = {q(url)}",
              f"header = {q('Authorization: Bearer ' + e['CLOUDFLARE_API_TOKEN'])}"]
elif kind == "anthropic":
    lines += ['url = "https://api.anthropic.com/v1/models"',
              f"header = {q('x-api-key: ' + e['ANTHROPIC_API_KEY'])}",
              'header = "anthropic-version: 2023-06-01"']
elif kind == "opencode_go":
    lines += ['url = "https://opencode.ai/inference/go/v1/models"',
              f"header = {q('Authorization: Bearer ' + e['OPENCODE_API_KEY'])}",
              'header = "User-Agent: copia/1.0"']
print("\n".join(lines))
EOF
}

# api_check NAME KIND VAR1 VAR2...: SKIP if none set, FAIL if only some are set.
api_check() {
  local name="$1" kind="$2" v set=0 unset=()
  shift 2
  for v in "$@"; do
    if [ -n "${!v:-}" ]; then set=$((set + 1)); else unset+=("$v"); fi
  done
  if [ "$set" -eq 0 ]; then
    skip "$name keys not set"
  elif [ ${#unset[@]} -gt 0 ]; then
    fail "$name partly configured, missing: ${unset[*]}"
  else
    curl_config "$kind" | check_api "$name"
  fi
}

api_check "Plaid" plaid PLAID_CLIENT_ID PLAID_SECRET
api_check "Groq" groq GROQ_API_KEY
api_check "Cloudflare" cloudflare CLOUDFLARE_ACCOUNT_ID CLOUDFLARE_API_TOKEN
api_check "Anthropic" anthropic ANTHROPIC_API_KEY
api_check "OpenCode Go" opencode_go OPENCODE_API_KEY

# --- Django ------------------------------------------------------------------

django_check() {
  local name="$1" out
  shift
  if out=$("$PY" manage.py "$@" 2>&1); then
    pass "$name"
  else
    fail "$name"
    printf '%s\n' "$out" | tail -n 15 | sed 's/^/      /'
  fi
}

if [ -f manage.py ]; then
  django_check "manage.py check" check
  django_check "no missing migrations" makemigrations --check --dry-run
  django_check "migrations applied" migrate --check
else
  skip "Django checks (no manage.py yet)"
fi

echo
if [ "$fails" -gt 0 ]; then
  echo "Preflight: $fails check(s) failed"
  exit 1
fi
echo "Preflight: OK"
