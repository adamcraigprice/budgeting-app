# Progress

<!-- What happened each session. Newest at the bottom (the last 40 lines are
     shown at the start of every session, so keep entries short).

Entry format:

## YYYY-MM-DD: task or summary
Changed: what was done.
Files: main files touched.
Next: anything unfinished, or the next task.
-->

## 2026-10-22: Project planned
Changed: Turned the brainstorm into vision, architecture, a 7-milestone roadmap and decisions, using
the answers on hosting (Vercel + Neon, no worker), privacy, AI (BYO keys, Groq default), USD and
investments. Filled in CLAUDE.md Rules and Commands. No application code yet.
Files: docs/vision.md, docs/architecture.md, docs/roadmap.md, docs/decisions.md, CLAUDE.md
Next: Milestone 1 task 1: preflight gate (scripts/preflight.sh + .env.example). CSV parsers need sample header rows (fake data) from BMO, CIBC and Wealthsimple exports.

## 2026-10-22: Plan audit
Changed: Checked every brainstorm item and Q1-Q5 answer against the docs; vision core features now
cover all of them. Roadmap gained the privacy note, an admin test, provider spend-limit and
zero-retention advice, model ID checks, no-global-key guard tests and notes on the keys and samples
each milestone needs. The cron skeleton and its /ship test moved into Milestone 1, and runway now
comes before term mode. Logged 13 assumptions in decisions.md. No application code.
Files: docs/vision.md, docs/roadmap.md, docs/decisions.md, docs/architecture.md
Next: Milestone 1 task 1 (preflight gate). Open: approve the extended AI allowed list before
Milestone 3. CSV parsers need sample header rows (fake data) from BMO, CIBC and Wealthsimple exports.
