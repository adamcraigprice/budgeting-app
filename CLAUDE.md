# Project rules

## Memory
This project keeps its memory in docs/. Before planning or coding, read
docs/progress.md, docs/roadmap.md and the open issues in docs/issues.md (the session start already
shows the latest progress, the open roadmap tasks and the open issues). docs/architecture.md and docs/decisions.md are too big to read whole: run
`bash scripts/docs_index.sh [architecture|decisions] [keyword]` for a line-numbered index, then Read
only the sections the task touches (offset and limit). Always check docs/decisions.md for the area
you are changing before anything architectural. Never contradict a logged decision without
flagging it to me first.

Keep each doc in the section structure it already has. Update sections in
place rather than appending notes at the bottom.

## After every task
- Tick the task in docs/roadmap.md
- Add a dated entry to docs/progress.md using the entry format at the top of that file
- If you made an architectural or library choice, log it in docs/decisions.md
- If the task fixes or changes an issue in docs/issues.md, update that entry's Status, Fix and
  Resolution (move it to Resolved when it's fixed)
- Update docs/architecture.md if structure, data model or services changed
- After committing, run the merge-task skill: push, open a PR into main and merge it

## Where knowledge goes
- A fact about the app (stack, data model, a service we use) goes in docs/architecture.md
- A problem a user reports or hits (bug, provider outage, confusing behaviour, setup trouble)
  goes in docs/issues.md as soon as it comes up, using the entry format at the top of that file,
  even when it's fixed in the same session; link it to the roadmap task, decision or PR that
  fixes it
- A one-line rule that always applies goes in the Rules section below
- A multi-step procedure we repeat (add a route, write a migration, deploy)
  becomes a project skill in .claude/skills/, only with my approval
- Never edit the framework skills in .claude/skills/ (build, plan-idea, add-feature, ship, project-init, make-skill, skill-suggestions, auto-continue). Project skills in that folder can be created and updated with my approval.

## How to work
- Plan before coding on anything bigger than a small fix
- Write or update tests alongside code; run them before saying a task is done
- Small commits with clear messages, one task per commit
- Ask me when something is ambiguous rather than guessing on product decisions

## Rules
- At the start of every session, if .venv is missing or requirements changed, run `bash scripts/setup_venv.sh` (the SessionStart hook normally does this). Cloud sessions have no .env: keys come from environment variables
- Run scripts/preflight.sh before every /build and /ship
- /ship also requires `check --deploy` passing with production settings and a test proving /cron/daily/ rejects requests without CRON_SECRET
- Always use .venv/bin/python and .venv/bin/pip
- Never read, print or commit .env, and never ask for keys in chat
- Every query is scoped to request.user
- Never store full account, card, transit or institution numbers; strip them during import
- Never send banking identifiers or statement files to the LLM
- All LLM calls go through the gateway
- The AI only proposes, the user confirms
- Plaid is read-only, nothing moves money
- No global Plaid or LLM keys in production code; every call uses the user's own encrypted keys
- Never use an LLM provider or tier whose terms allow training on prompts
- Uploaded statements are parsed in memory and never written to disk
- No background workers: work runs in a request, the daily cron or a webhook, resumable within Vercel's 300s limit
- Money is Decimal and all math is in Python, never floats and never the LLM
- Never run migrations at request time
- No service worker and no on-device copies of pages: `no-store` covers the installed app too
- Works with AI off: an ask button, follow-up or palette question is an extra, never the only way
- A link to a merchant's transactions quotes the name (`transactions.search.exactly`)

## Commands
Always call the venv binaries directly; the shell may not have .venv activated.
- Create venv and install (idempotent): `bash scripts/setup_venv.sh`
  (by hand: `uv venv --python 3.13 .venv`, `.venv/bin/python -m ensurepip --upgrade`, then
  `.venv/bin/python -m pip install -r requirements.txt -r requirements-dev.txt`; ensurepip only
  installs `pip3`, so call pip through python)
- Preflight (before every /build and /ship): `bash scripts/preflight.sh`
- Dev server: `.venv/bin/python manage.py runserver`
- Migrations: `.venv/bin/python manage.py makemigrations` then `.venv/bin/python manage.py migrate`
- Tests: `.venv/bin/python -m pytest`
- Lint and format: `.venv/bin/python -m ruff check .` and `.venv/bin/python -m ruff format --check .`
- Vendor frontend libraries (after changing a pin in the script): `bash scripts/vendor_assets.sh`
- Deploy check: `DJANGO_SETTINGS_MODULE=config.settings.production .venv/bin/python manage.py check --deploy`
- AI eval (DEBUG, your seeded keys, AI on): `.venv/bin/python manage.py ai_eval --provider groq --model <model-id> --email <dev user>` (`--case <id>` to run some)
- Plaid webhooks in dev: `ngrok http 8000`, then set APP_BASE_URL to the ngrok URL and add its host to DJANGO_ALLOWED_HOSTS (steps in architecture.md, Webhooks)
- Showcase screenshots (dev server running): `.venv/bin/python scripts/showcase/capture.py --prepare --reset`, then `.venv/bin/python scripts/showcase/capture.py` (`--only <name>`, `--copy-to <dir>`)
- Deploy (only from /ship, after asking me): `git push origin main:production` (Vercel deploys only the `production` branch; first-time setup in architecture.md, Deploy)

## Framework settings
- Skill suggestions: default
- Auto-continue: default

## Code graph (Graphify)
The SessionStart hook rebuilds `graphify-out/` (gitignored, AST only, no LLM, about 13 s cold and under 1 s cached; `graphify` is pinned in requirements-dev.txt). Hooks nudge before a search or read; they do nothing when `.venv/bin/graphify` or the graph is missing.
- For "where is X, what calls it, how does A reach B" questions, run `.venv/bin/graphify explain "path/file.py::name()"` or `.venv/bin/graphify path "<A>" "<B>"` before grepping. Plain `graphify query "<question>"` is noisy on this repo (it truncates): prefer explain and path with exact symbol names; a name that matches several files asks you to retry with `path::symbol()`.
- Read raw files only for the lines the graph or grep already located (Read with offset and limit).
- Never read graphify-out/GRAPH_REPORT.md (51 KB) except for a broad architecture review.
- After editing code files, run `.venv/bin/graphify update .` (AST only, cached).
- Put these rules in the prompt of any subagent that explores code.
