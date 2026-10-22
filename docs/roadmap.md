# Roadmap

<!-- Milestones in build order. Each task should fit in one session.
     Tick tasks as they're done; don't delete them.

Milestone format:

## Milestone N: name
Goal: what's usable when this milestone is done.
- [ ] Task
- [ ] Task
-->

## Milestone 1: Secure MVP with manual accounts and CSV import
Goal: I can log in with 2FA, add my accounts manually, import BMO/CIBC/Wealthsimple CSVs with review
and undo, categorize spending, set budgets and see basic charts. All data is encrypted and user-scoped.
- [ ] Preflight gate: scripts/preflight.sh (PASS/FAIL/SKIP per check, non-zero on FAIL, never echoes secrets) + committed .env.example
- [ ] Project skeleton: pinned requirements, config/settings split via django-environ, dj-database-url, WhiteNoise, custom User (UUID, email) before the first migration, base template with vendored HTMX/Alpine/Chart.js, pytest + ruff, smoke test
- [ ] Auth: allauth email login, invite-only signup, TOTP 2FA + recovery codes, django-axes, idle session timeout, production HTTPS/cookie/HSTS/CSP settings
- [ ] Security foundation: encrypted field + blind index + key rotation command, OwnedModel and scoped view mixins, AuditEvent + services pattern, cross-user access test that covers every URL
- [ ] Manual accounts: Account (all types, CAD/USD) and BalanceSnapshot, create/edit/archive, manual balance updates
- [ ] Categories and transactions: default + custom categories, manual transactions, list with filters, recategorize once and it's remembered, mark transfers
- [ ] Import pipeline with the BMO CSV parser: in-memory upload (one file per request), keep only transaction rows, strip identifiers, review, confirm, undo batch
- [ ] CIBC and Wealthsimple CSV parsers (chequing, credit card, investment activity), bank detection, multi-file upload into one review (needs sample headers from me)
- [ ] Column-mapping screen for unrecognized CSV layouts, saved per header signature
- [ ] Import intelligence: basic merchant normalization, rules + learned categories, low-confidence flags, duplicates across overlapping statements, automatic transfer matching
- [ ] Budgets: per-category budgets (daily/weekly/monthly), progress bars ("$180 of $250 dining this week"), daily/weekly/monthly views
- [ ] Basic charts dashboard: category donut, spending over time by category (line + stacked bar), income vs expenses

## Milestone 2: Plaid (BYO keys, Sandbox) and net worth
Goal: users connect their own Plaid keys, link accounts that stay in sync without a worker, and see
net worth in CAD (USD converted), including over time.
- [ ] BYO Plaid credentials: Connect Plaid page, validate on save via /institutions/get (connected/invalid/sandbox-only), encrypted, last 4 only, rotate/delete (delete revokes items), dev seeding command
- [ ] Plaid Link flow: link token (Transactions, optional Investments, CA, 730 days, webhook URL), token exchange, PlaidItem, accounts mapped to our types and currencies
- [ ] Transactions sync: resumable cursor sync within a time budget, pending to posted, removals, Plaid category mapping, "Sync now" button, sync-if-stale (>24h) after login via HTMX
- [ ] Balances and investments: balance snapshots, holdings snapshot + securities, investment transactions and contributions
- [ ] Webhooks + daily cron: verified Plaid webhooks (ES256 JWT, key by kid, iat, body hash), /cron/daily/ with CRON_SECRET bearer check, job registry, time budget; ngrok dev notes
- [ ] Reconnect banner: item error and consent-expiry states, Link update mode (never remove-and-relink)
- [ ] Dedupe Plaid vs imported transactions (account, date window, amount, merchant similarity), with tests on overlapping fixtures
- [ ] FX: ExchangeRate from the Bank of Canada Valet API (daily cron + on demand), CAD conversion helper, USD accounts shown native + CAD
- [ ] Net worth dashboard: total, by account, by type (cash/registered/non-registered/debt), over-time graph, allocation from holdings

## Milestone 3: Statement PDFs, redaction and read-only AI
Goal: PDF statements import locally, the redaction pipeline is proven by tests, and users who turn AI
on (with their own free key) get AI categorization and a read-only chat.
- [ ] PDF statements with pdfplumber in memory (BMO, CIBC, Wealthsimple layouts), headers/summaries discarded first, mapping fallback, never sent to an LLM
- [ ] Merchant cleanup v2: "TST-PIZZA NOVA 1234 TOR" to "Pizza Nova", e-transfer names to "E-transfer (sent/received)" or a user label, bill-payment account numbers and phone numbers stripped, backfill command
- [ ] Redaction scanner: card numbers with Luhn, long digit strings, transit/institution formats, postal codes, emails, phones, SIN, Plaid token and API key shapes; unit tests
- [ ] AI settings page: per-user toggle (off by default), the exact allowed/never lists, BYO keys per provider (validate, encrypt, last 4, rotate, delete), per-task model choice, no-training rule, Groq setup guide (Cloudflare/Anthropic optional)
- [ ] LLM gateway: Groq + Cloudflare (OpenAI-compatible) and Anthropic adapters, task-model routing file, scanner blocks + alerts, per-user caps and per-request max_tokens, 429 backoff, redacted call log, import-guard test
- [ ] Leak tests: realistic fake statements (CSV/PDF) and Plaid payloads through import, cleanup and every prompt builder; assert no sensitive pattern reaches a prompt
- [ ] AI categorization: cleaned rows in batches to the small model with strict JSON output, only uncategorized/low-confidence rows, queued and retried on rate limits, never overrides user rules
- [ ] Read-only chat Q&A: cached financial profile, read-only tools (spending, budgets, net worth, income/expenses), HTMX chat, AI activity log page, investment-education disclaimer, no stock picks

## Milestone 4: AI proposals and life-phase planning
Goal: income and expenses are modelled as dated periods with net pay and runway, and I can tell the AI
about changes in plain language, preview its proposals and confirm them.
- [ ] Income periods and dated recurring expenses: models, CRUD UI, standard monthly budget view with income sources, projected cash flow
- [ ] Net pay estimator: federal + Ontario brackets, CPP/CPP2, EI, Ontario surtax and health premium in versioned yearly tables, labelled as an estimate, tested against known examples
- [ ] AIProposal framework: strict-schema proposal tools, Django validation, Python-computed preview, confirm/reject/tweak UI, apply via services in one transaction (audited as AI), no delete or money tools
- [ ] Natural-language updates in chat (e.g. new co-op Jan-April $10k/month pre-tax + $795 rent until April) as one bundle, and "tighten my budget this week" recommendations
- [ ] AI eval: 10 realistic natural-language updates with expected proposals, `manage.py ai_eval --provider --model` scorecard for any provider, offline schema check of expected answers
- [ ] Optional term mode: settings toggle, co-op/school term templates layered on income periods, school-term spending plan from co-op savings; turning it off needs no migration
- [ ] Runway calculator: "at current spending your savings last X months", using liquid assets, trailing spend and income periods

## Milestone 5: Insights, goals and the rest of budgeting
Goal: the app coaches me: safe to spend, rollover, sinking funds, goals, scenarios, contribution room,
proactive insights, weekly check-ins, monthly summaries and every planned graph.
- [ ] Safe to spend today (remaining budget / days left) and rollover (carry forward or move to savings), settled at period close
- [ ] Sinking funds for planned big costs (trip, laptop, tuition): target, date, required contribution, progress
- [ ] Recurring expense detection from transactions and subscription audit ("6 subscriptions totaling $87/mo")
- [ ] Contribution room tracker (TFSA, FHSA, RRSP): CRA room entered yearly, contributions in CAD at contribution-date FX, TFSA withdrawal and FHSA carryforward rules, overcontribution warnings
- [ ] Goal planning ("$10k by August": required per week/month in Python, progress) + an AI proposal tool for goals
- [ ] Scenario simulator ("eat out 3x a week" shows savings over 6 months), computed in Python, can be set up from chat
- [ ] Remaining graphs: month-over-month and week-over-week, savings rate, top merchants, calendar heatmap, dining-out streak and no-spend days, month-end projection
- [ ] Proactive insights and weekly check-ins: rule-based insight cards, check-in generated by the daily cron when due (AI prose when on, template otherwise)
- [ ] Monthly summary: what changed, what went well, what to watch; numbers from Python, prose by AI when on; generated by the daily cron when due, with history

## Milestone 6: Deploy and share with friends
Goal: the app runs free on Vercel + Neon, friends can be invited and onboard themselves, and users can
export or delete everything.
- [ ] Vercel deploy: vercel.json (routes, daily cron), Python entry point exposing `application`, build step (collectstatic; migrations on Neon's direct URL in production builds only), Neon production settings, DatabaseCache, fresh production secrets, SMTP, `check --deploy` passing, test that cron rejects requests without CRON_SECRET
- [ ] Data export and delete (PIPEDA): streamed export of all user data, one-click delete with re-auth (password + TOTP), Plaid items revoked, keys deleted, audited
- [ ] Audit log viewer: user vs AI vs system changes with linked proposals, filters
- [ ] Plaid setup guide (screenshot placeholders, Trial plan notes) and friend onboarding: invite links, first-run checklist
- [ ] Hardening pass: CSP and header review, error pages, logs without secrets, rate limits on upload/webhook/cron, /ship dry run

## Milestone 7: Later ideas
Goal: not planned yet. Promote an item with /add-feature when it's wanted.
- [ ] Mobile PWA
- [ ] Receipt photo scanning that splits a receipt into categories
- [ ] Splitwise-style shared expenses and shared budgets with a partner or roommate
- [ ] Tax season helper (T2202 tuition credits, FHSA and RRSP deduction planning)
- [ ] Bill and price increase alerts ("your phone bill went up $10")
- [ ] Email/push weekly digest
- [ ] "Cooling off" mode where the AI talks me out of impulse buys over a set amount
- [ ] Gamification
- [ ] Local categorization model, so even descriptions stay on the server
- [ ] Shared login across my other apps (one account for the platform)
- [ ] Investment returns tracking, including holdings derived from Wealthsimple CSV activity
