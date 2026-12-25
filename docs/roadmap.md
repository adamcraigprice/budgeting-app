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
- [x] Preflight gate: scripts/preflight.sh (PASS/FAIL/SKIP per check, non-zero on FAIL, never echoes secrets) + committed .env.example
- [x] Project skeleton: pinned requirements, config/settings split via django-environ, dj-database-url, WhiteNoise, custom User (UUID, email) before the first migration, base template with vendored HTMX/Alpine/Chart.js, pytest + ruff, smoke test
- [x] Auth: allauth email login, invite-only signup (a `create_invite` command makes the first invite), TOTP 2FA + recovery codes, django-axes (it lists Django up to 6.0: test it on 6.1, else use allauth's login rate limits), idle session timeout, admin limited to users and invites (with a test), production HTTPS/cookie/HSTS/CSP settings
- [x] Security foundation: encrypted field (built on `core.crypto`) + blind index + key rotation command (also re-encrypts allauth MFA secrets), OwnedModel and scoped view mixins, AuditEvent + services pattern, cross-user access test that covers every URL
- [x] Manual accounts: Account (all types, CAD/USD) and BalanceSnapshot, create/edit/archive, manual balance updates
- [x] Categories and transactions: default categories (dining, groceries, rent, transit, subscriptions, travel, shopping, ...) + custom ones, manual transactions, list with filters, recategorize once and it's remembered, mark transfers
- [x] Import pipeline with the BMO CSV parser: in-memory upload (one file per request), keep only transaction rows, strip identifiers, review, confirm, undo batch (needs a BMO sample header row from me)
- [x] Daily cron skeleton: /cron/daily/ with a constant-time CRON_SECRET bearer check that rejects every request when CRON_SECRET is unset, job registry, TimeBudget, a first job that purges pending import rows older than 7 days, test that requests without CRON_SECRET are rejected
- [x] CIBC and Wealthsimple CSV parsers (chequing, credit card, investment activity), bank detection, multi-file upload into one review (needs sample headers from me)
- [x] Column-mapping screen for unrecognized CSV layouts, saved per header signature
- [x] Import intelligence: basic merchant normalization (e-transfers become "E-transfer (sent/received)", never a plaintext name), rules + learned categories, low-confidence flags, duplicates across overlapping statements and accounts (a file already imported to any account is flagged by its SHA-256), automatic transfer matching
- [x] Budgets: per-category budgets (daily/weekly/monthly), progress bars ("$180 of $250 dining this week"), daily/weekly/monthly views; CAD rows only until FX lands in Milestone 2
- [x] Basic charts dashboard: category donut, spending over time by category (line + stacked bar), income vs expenses; CAD rows only until FX lands in Milestone 2

## Milestone 2: Plaid (BYO keys, Sandbox) and net worth
Goal: users connect their own Plaid keys, link accounts that stay in sync without a worker, and see
net worth in CAD (USD converted), including over time.
- [x] UI design pass: one self-hosted stylesheet (CSP-safe: no CDN, no inline styles; our own CSS or a vendored minimal base, the choice logged), a clean, uncluttered layout with grouped navigation that later pages slot into (Overview: Dashboard; Money: Accounts, Transactions, Import; Planning: Budgets, Categories; an account menu for email, 2FA, password and sign out), responsive with a mobile menu, consistent forms, tables, buttons, messages and empty states, light and dark themes with chart colours to match, accessible (contrast, focus, keyboard), allauth pages styled too; browser-check screenshots of every page
- [x] BYO Plaid credentials: Connect Plaid page, validate on save via /institutions/get (connected/invalid/sandbox-only), encrypted, last 4 only, rotate (a new secret keeps items; another client_id revokes the old items first) and delete (revokes items), dev seeding command, guard test that no app code or settings read PLAID_* variables (needs your Plaid Sandbox keys in .env, dev only)
- [x] Plaid Link flow: link token (Transactions, optional Investments, CA, 730 days, webhook URL), token exchange, PlaidItem, accounts mapped to our types and currencies, check whether Wealthsimple is offered (/institutions/search, CA)
- [x] Transactions sync: resumable cursor sync within a time budget, pending to posted, removals, Plaid category mapping, the same identifier stripping, merchant cleanup, rules and transfer matching as imports before saving, "Sync now" button, sync-if-stale (>24h) after login via HTMX
- [x] Balances and investments: balance snapshots, holdings snapshot + securities, investment transactions and contributions
- [x] Webhooks + Plaid cron job: verified Plaid webhooks (ES256 JWT, key by kid, iat, body hash), Plaid sync registered as a /cron/daily/ job within its time budget; ngrok dev notes
- [x] Reconnect banner: item error and consent-expiry states, Link update mode (never remove-and-relink)
- [x] Dedupe Plaid vs imported transactions (account, date window, amount, merchant similarity), with tests on overlapping fixtures
- [x] FX: ExchangeRate from the Bank of Canada Valet API (daily cron job + on demand), CAD conversion helper, USD accounts shown native + CAD, USD transactions counted in CAD budgets and charts at the transaction-date rate
- [x] Net worth dashboard: total, by account, by type (cash/registered/non-registered/debt), over-time graph, allocation from holdings

## Milestone 3: Statement PDFs, redaction and read-only AI
Goal: PDF statements import locally, the redaction pipeline is proven by tests, and users who turn AI
on (with their own free key) get AI category suggestions and a read-only chat.
- [x] PDF statements with pdfplumber in memory (BMO, CIBC, Wealthsimple layouts), headers/summaries discarded first, mapping fallback, never sent to an LLM
- [x] Merchant cleanup v2: "TST-PIZZA NOVA 1234 TOR" to "Pizza Nova", user labels for e-transfer counterparties such as "Rent" (matched by a blind index, the name is never stored in plaintext), long digit strings, reference numbers, bill-payment account numbers and phone numbers stripped, backfill command
- [x] Redaction scanner: card numbers with Luhn, long digit strings, transit/institution formats, postal codes, emails, phones, SIN, Plaid token and API key shapes; unit tests
- [x] AI settings page: per-user toggle (off by default), the exact allowed/never lists (the allowed list must also name chat messages, the financial profile and account types: wording needs my OK), BYO keys per provider (validate, encrypt, last 4, rotate, delete), per-task model choice, no-training rule, setup guides: Groq (turn on zero data retention), optional Cloudflare, optional Anthropic (set a monthly spend limit)
- [x] LLM gateway: Groq + Cloudflare (OpenAI-compatible) and Anthropic adapters, task-model routing file with model IDs checked against each provider's live model list (pick the Cloudflare small model), scanner blocks (logged with the pattern type only, shown on the AI activity page), per-user caps and per-request max_tokens, 429 backoff, redacted call log, import-guard test, guard test that no app code reads the LLM key variables (needs your GROQ_API_KEY in .env, dev only; Cloudflare and Anthropic optional)
- [x] Leak tests: realistic fake statements (CSV/PDF) and Plaid payloads through import, cleanup and every prompt builder; assert no sensitive pattern reaches a prompt
- [x] AI suggestions: categories (and tidier merchant names) for uncategorized/low-confidence rows from the small model, sent only the cleaned merchant, date, amount and category, in batches with strict JSON output; shown on the import review or as accept/accept-all suggestions for saved rows, applied only when accepted; queued and retried on rate limits, never override user rules
- [x] Read-only chat Q&A: cached financial profile, read-only tools (accounts by type and net worth, transactions with cleaned fields only, spending, budgets, income/expenses), HTMX chat, AI activity log page, investment-education disclaimer, no stock picks
- [x] AI rate limits: pace requests against each provider's live limits, lighter suggestion batches, a clear limit message and a progress bar

## Milestone 4: AI proposals and life-phase planning
Goal: income and expenses are modelled as dated periods with net pay and runway, and I can tell the AI
about changes in plain language, preview its proposals and confirm them.
- [x] Income periods and dated recurring expenses: models, CRUD UI, standard monthly budget view with income sources, projected cash flow
- [x] Net pay estimator: federal + Ontario brackets, CPP/CPP2, EI, Ontario surtax and health premium in versioned yearly tables, labelled as an estimate, tested against known examples
- [x] AIProposal framework: strict-schema proposal tools, Django validation, Python-computed preview, confirm/reject/tweak UI, apply via services in one transaction (audited as AI), no delete or money tools
- [x] Natural-language updates in chat (e.g. new co-op Jan-April $10k/month pre-tax + $795 rent until April) as one bundle whose preview shows the effect on projected monthly savings, and "tighten my budget this week" recommendations
- [x] AI eval: 10 realistic natural-language updates with expected proposals, `manage.py ai_eval --provider --model` scorecard for any provider (DEBUG only, through the gateway with the dev user's seeded keys), offline schema check of expected answers
- [x] Runway calculator: "at current spending your savings last X months", using liquid assets, trailing spend and income periods
- [x] Optional term mode: settings toggle, co-op/school term templates layered on income periods, school-term spending plan and runway from co-op savings; turning it off needs no migration

## Milestone 5: Insights, goals and the rest of budgeting
Goal: the app coaches me: safe to spend, rollover, sinking funds, goals, scenarios, contribution room,
proactive insights, weekly check-ins, monthly summaries and every planned graph.
- [x] Safe to spend today (remaining budget / days left) and rollover (carry forward or move to savings), settled at period close
- [x] Sinking funds for planned big costs (trip, laptop, tuition): target, date, required contribution, progress
- [x] Recurring expense detection from transactions and subscription audit ("6 subscriptions totaling $87/mo")
- [x] Contribution room tracker (TFSA, FHSA, RRSP): CRA room entered yearly, contributions in CAD at contribution-date FX, TFSA withdrawal and FHSA carryforward rules, overcontribution warnings
- [x] Goal planning ("$10k by August": required per week/month in Python, progress) + an AI proposal tool for goals
- [x] Scenario simulator ("eat out 3x a week" shows savings over 6 months), computed in Python, can be set up from chat
- [x] Remaining graphs: month-over-month and week-over-week, savings rate, top merchants, calendar heatmap, dining-out streak and no-spend days, month-end projection
- [x] Proactive insights and weekly check-ins: rule-based insight cards, check-in generated by the daily cron when due (AI prose when on, template otherwise)
- [x] Monthly summary: what changed, what went well, what to watch; numbers from Python, prose by AI when on; generated by the daily cron when due, with history

## Milestone 6: Deploy and share with friends
Goal: the app runs free on Vercel + Neon, friends can be invited and onboard themselves, and users can
export or delete everything.
- [x] Vercel deploy: vercel.json (routes, daily cron), Python entry point exposing `application`, build step (collectstatic; migrations on Neon's direct URL in production builds only), Neon production settings, DatabaseCache (+ `createcachetable` in the build), confirm Vercel sets `X-Real-IP` (lockouts key on it), fresh production secrets, SMTP via EMAIL_URL, `check --deploy` passing, the CRON_SECRET rejection test passing with production settings
- [x] Data export and delete (PIPEDA): streamed export of all user data, one-click delete with re-auth (password, plus TOTP when 2FA is on), Plaid items revoked, keys deleted, audited
- [x] Audit log viewer: user vs AI vs system changes with linked proposals, filters
- [x] Plaid setup guide (screenshot placeholders, Trial plan notes) and friend onboarding: invite links, a privacy note before signup and in settings (one server key: what's encrypted, that I could technically read their data and keys, what the AI sees, export and delete), first-run checklist
- [x] Hardening pass: CSP and header review, error pages, logs without secrets, rate limits on upload/webhook/cron, /ship dry run

## Milestone 7: Later ideas
Goal: not planned yet. Promote an item with /add-feature when it's wanted.
- [x] Mobile PWA (Milestone 17: installable, no service worker, so nothing is kept offline)
- [ ] Receipt photo scanning that splits a receipt into categories
- [ ] Splitwise-style shared expenses and shared budgets with a partner or roommate
- [ ] Tax season helper (T2202 tuition credits, FHSA and RRSP deduction planning)
- [ ] Bill and price increase alerts ("your phone bill went up $10")
- [ ] Email/push weekly digest
- [ ] "Cooling off" mode where the AI talks me out of impulse buys over a set amount
- [ ] Gamification
- [ ] Local categorization model, so even descriptions stay on the server
- [ ] Shared login across my other apps (one account for the platform)
- [x] Investment returns tracking, including holdings derived from Wealthsimple CSV activity
- [x] Investment returns: `banking/returns.py` (value vs net money put in, dividends and interest, fees, XIRR once there's a year, a pooled total, in CAD), Plaid's `cost_basis` into `book_cost`, a Returns card and per-holding gains on the account page, an Accounts → Returns tab (under More); tests; browser check (see docs/features/investment-returns.md)
- [x] Returns chat tool: a read-only `get_investment_returns` (per account by type and a total, amounts as strings, no names or identifiers) in the accounts toolset, leak-test case and chat tests; live check
- [x] Holdings status: record when Plaid can't provide holdings (`PRODUCTS_NOT_SUPPORTED`, as for the CIBC TFSA) and say so on the account page instead of an empty state (see docs/features/investment-holdings-without-plaid.md)
- [x] TFSA contribution room check for accounts without Plaid investment activity: test that CIBC deposits count through `registered_flow`, fix the rule if not, note on the account page
- [x] Manual holdings: add or edit holdings on an investment account (free-text name and ticker, quantity, price, value, currency, as-of date), replace the day's snapshot, balance vs holdings difference, net worth allocation uses it
- [ ] CIBC holdings import (needs your fake-data header rows of a CIBC holdings or activity export): holdings parser through the import review, or holdings derived from activity (shared with the Wealthsimple item above; revisits the buys-and-sells decision)

## Milestone 8: One-off expenses in forecasts
Goal: a trip or a big single purchase no longer inflates predictions; every forecast says how much
one-off spending it left out and can include it. Spec: docs/features/one-off-expenses.md.
- [x] One-off detection and marking: `Transaction.one_off` (auto/yes/no) + migration, `transactions/oneoffs.py` (12-month category medians, $250 and 3x rule, recurring charges never one-off, reasons and totals), the One-off choice on the transaction form, a list badge, the One-off spending page with Mark / Unmark, tests
- [x] Trips: `planning.Trip` (name enc, start and end, at most 90 days) with audited services and pages under Planning → Trips; expenses in a trip's dates are one-off except recurring bills; trips on the One-off spending page; cross-user cases
- [x] Forecasts leave one-offs out: optional exclusion in `charts.income_vs_expenses` / `trends.expense_rows`, used by the runway, terms, scenarios (incl. `category_stats`) and the month-end projection; the shared "Leaving out $X" notice with the `?one_offs=include` switch on those pages and the dashboard; browser check
- [x] Averages in check-ins, summaries, tighten and the AI: the check-in's 12-week and the summary's 3-month averages and tighten's usual week without one-offs (with the amount noted); the AI profile and average tools without one-offs plus `include_one_offs`, Trip in the profile fingerprint, leak test with a planted trip name; live AI check

## Milestone 9: AI-first data entry and guided setup
Goal: anything editable can be changed by asking the chat (confirm still required), the chat
explains what a change saves, and a beginner can set everything up in a guided chat. Spec:
docs/features/ai-first-setup.md. Trip tasks come after Milestone 8.
- [x] Proposal framework for changes: split proposals.py into `ai/kinds/`, generic object refs (`ai/refs.py`, replacing goal_ref), `update_`/`end_` verbs, `AIProposal.verb` + migration, guard tests (new prefixes, the never-available list, "fund" allowed), read tools `get_plan_items` and `get_categories` with leak cases, profile fingerprint sources
- [x] Toolsets and the prompt budget: tool groups, Python picker (question words, opening page, toolsets used earlier), `use_tools` tool, the 6,500-token budget test for every combination, live Groq free-tier check
- [x] Planning tools: update and end income periods and recurring expenses, tuition years, terms (incl. templates), contribution room, FHSA details, term mode, confirm a detected recurring charge; eval cases
- [x] Money-side tools: manual accounts (add, update, archive, record a balance), categories (add, rename, archive), recategorize transactions found by `find_transactions`, merchant labels, sinking funds (add, update); eval cases
- [x] Budget savings answer: "what does this save" in the budget kinds' preview and tool result (recent category average vs the new budget, one-offs left out), plus the existing plan effect; the "$300 on eating out" eval case
- [x] Delete proposals: `delete_` kinds for the planning rows, goals, funds, labels and manual transactions; red cards with a cascade preview, confirmed one by one, never in Confirm all; decision follow-up and tests
- [x] Setup chat: `Conversation.kind` and `setup_state` + migration, `ai/setup.py` topics (filled checks, toolsets, prompt additions, templated openers), Next/Skip, topic-scoped history, the checklist's "Set up with AI" step; browser check
- [x] Replaced, not built (2026-11-16): Milestone 10's assistant panel tasks do this instead. Was: AI-first entry points: dashboard Ask box, "Ask AI to change this" with a prefilled question on each editable page, Ask AI first in the menu, AI-off fallbacks; browser check
- [x] Trip and one-off tools (after Milestone 8): add, update and delete trips, mark or unmark a transaction one-off; `get_trips`; eval cases
- [x] Setup and tool evals: scripted multi-turn setup cases, the per-tool cases in the scorecard, a live run on Groq's free tier recording tokens, waits and pass rate

## Milestone 10: UI overhaul
Goal: five sections (Home, Assistant, Spending, Plan, Accounts) with short tab rows instead of a
21-item sidebar, a calm minimal look, a Home page that fits one screen, and the assistant docked
on every page. Spec: docs/features/ui-overhaul.md. No URL or model changes.
- [x] App shell: `core.navigation` as five sections with tabs, a "More" menu and flags; base.html sidebar (5 items), section tab row and a two-item account menu; bottom bar under 900px; renames (Home, Assistant, Bills, Goals & funds with a switch); navigation tests; browser check
- [x] Settings hub: Settings as grouped links (Preferences with theme, term mode and FHSA; Organize with Categories, Labels and column mappings; Assistant; Security; Your data; Getting started); those pages show Settings as their section; old labels fixed in help text, checklist and guide
- [x] Visual refresh: new tokens (neutral surfaces, one accent, spacing and type scale), page header, cards, buttons, forms, tables and empty states in app.css; line-icon sprite through vendor_assets.sh; contrast test updated; browser check of each section in both themes at 390px and desktop
- [x] Home: key numbers row (safe to spend, spent vs budgets, projection, net worth), one "Needs you" list (reconnects, imports, proposals, suggestions, check-in, room warnings, detected subscriptions), top 3 insights, category chart; the other two charts move to Trends; tests
- [x] Assistant panel: Ask button on every page (AI on; a plain `?from=` link without JS), `/ai/panel/` loading the chat by htmx, `dock.js` (open state, focus, Escape), session-kept conversation, New chat and Full page links, the page key into `toolsets.PAGES` for every section, starter questions per section, full-screen sheet on phones; cross-user and budget tests; browser and live check
- [x] Proposals in the panel: Confirm and Reject by htmx inside the panel, the page behind reloading with the panel open, Tweak and deletes opening the full page, a waiting count on the Assistant item; tests; browser check
- [x] Assistant page: tabs Chat, Proposals, Suggestions, Activity; tidier chat list; header wording fixed (deletes are proposals now); AI-off state; browser check
- [x] Page pass: every list and detail page on the one header pattern, cross-links the tabs replace removed, consistent empty states and actions; architecture.md and the project skills that name the sidebar groups updated; full browser check

## Milestone 11: More AI capacity on free tiers
Goal: when Groq's free daily limit for a model runs out, the AI carries on with the same model on
Cloudflare Workers AI (also no training on prompts) instead of stopping, roughly doubling daily
chat capacity at the same quality. Your choice (option A, 2026-11-18).
- [x] Provider fallback: when a call is refused for a daily limit (and the user has a working key for another provider), retry on the next provider's model of the same size (Groq gpt-oss-120b → Cloudflare `@cf/openai/gpt-oss-120b`), for chat, proposals and suggestions; resumable turns keep working; the AI settings and activity pages say which provider answered; a live check of Cloudflare tool calling (single-turn and setup eval cases) with the keys in CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN; tests
- [x] Faster labeling: suggestions ask once per merchant (same merchant, direction and currency) instead of once per row, the answer on every row of the group, 40 merchants a call; tests
- [x] Faster chat: chat and proposals go to Cloudflare first when the default is Groq and a Cloudflare key works (Groq takes over when its day is used up), Groq's chat cap 2,000 → 1,200; live check

## Milestone 12: Brokerage activity import and derived holdings
Goal: import Wealthsimple, Qtrade and Disnat activity exports into the investment ledger and
derive each account's holdings from it (wealth-sleuth's approach), for accounts Plaid can't give
holdings for. Spec: docs/features/brokerage-activity-import.md.
- [x] Activity ledger groundwork: import fingerprint (`import:<sha256>`) and batch link on InvestmentTransaction, `book_cost` and a `derived` source on HoldingSnapshot, an investment-activity ImportBatch kind with `PendingInvestmentRow` staging (encrypted raw text, purged like ImportRow), migrations, cross-user and purge tests
- [x] Wealthsimple activity CSV: parser (wealth-sleuth's columns and type map, MoneyMovement sign rule), review and confirm into the ledger, duplicate fingerprints skipped, registered contributions and withdrawals flagged, undo; tests against fake-data rows
- [x] Derived holdings: `banking/derive.py` replays an account's ledger (average cost, sells at average cost, signed transfers, splits keep total cost, the TRP→SOBO spinoff table, cash per currency), snapshot dated the last activity at last trade prices with book cost, rebuilt on confirm and undo, off when Plaid provides holdings; account page label, book cost and incomplete-history warnings; allocation and contribution-room tests
- [x] Qtrade activity export: the HTML-table `.xls` read with the standard library's html.parser (no lxml), its type map, garbage footer rows skipped; tests
- [x] Disnat activity export: `.xlsx` read from memory with openpyxl (new pin), per-row currency, quantity ignored on non-trade rows, Disnat name and account-ID cleanup, legacy binary `.xls` refused with a message; tests
- [ ] Yours (optional): fake-data header rows of a Wealthsimple activity CSV, a Qtrade `.xls` and a Disnat export, to check the layouts taken from wealth-sleuth

## Milestone 13: Approved sign-up and admin-only 2FA
Goal: anyone can sign up without an invite, but an admin approves each account from an email
first; admins sign in without 2FA and are asked for it only when opening the admin panel.
Spec: docs/features/approved-signup-and-admin-2fa.md.
- [x] Open sign-up with pending accounts: `User.approval` (approved|pending), `approval_decided_at`/`_by`, migration; the adapter opens signup to everyone, invite signups stay approved, the rest are saved pending and inactive; "Waiting for approval" page for pending sign-ins and after email confirmation; sign-up link on the sign-in page; User admin shows and filters approval; tests that a pending user reaches no app page or API
- [x] Approval emails: on email confirmation every active superuser gets a branded "Review sign-up" email; `/signup/review/<signed token>/` (no sign-in, 7-day signed link, rate limited, no-store) with Approve and Decline buttons; audited `approve_signup`/`decline_signup` with a conditional update; approved and declined emails to the person; decline deletes the account; daily cron purges pending accounts after 14 days; tests and a browser check
- [x] Admin-only 2FA: staff skip the 2FA step at sign-in (an `AuthenticateStage` subclass in the adapter's login stages); every `/admin/` page needs 2FA set up (else redirect to setup with a message) and a code entered this session (allauth's `mfa_reauthenticate`, back to the page after); non-staff keep 2FA at sign-in; tests pinned to allauth 65.20.1 behaviour; browser check; privacy note, signup copy, vision and architecture updated

## Milestone 14: Plaid data freshness
Goal: the app knows when Plaid last heard from each bank, warns when an Item is failing behind
200 OK answers, and never shows an old Plaid balance as today's. Fixes ISSUE-2 in docs/issues.md.
- [x] Detect silently failing Items: during sync call `/item/get` (free) and save `status.transactions` and `status.investments` `last_successful_update` and `last_failed_update` on PlaidItem (migration). Plaid answers 200 with cached data while an Item fails, so flag an Item as "not updating" when its last failed update is newer than its last successful one, or the last success is more than 3 days old; show "Plaid last updated this bank on ..." on Bank connections and on its accounts, a warning banner while it's not updating (with a link to Plaid's Item Debugger and the guide's "out of date" section), and keep it out of the reconnect banner unless Plaid also returns an error
- [x] Bank-wide outages: for a not-updating Item, call `/institutions/get_by_id` with `include_status` (free) at most once a day per institution and say in the banner when Plaid reports a low success rate for that bank's transaction updates, so the user knows it's Plaid's side and not their login
- [x] Stop recording stale balances: save `/accounts/get` balances under the last update's date instead of today, skip a balance that's older than the account's newest snapshot, and never overwrite a hand-entered balance with an older Plaid one; tests with a failing Item
- [ ] Optional, ask first: an "Ask the bank now" button using `/transactions/refresh` (included in the Trial plan, billed per call on paid plans); needs a decision on cost and rate limits

## Milestone 15: Portfolio showcase
Goal: a public page for employers that explains Copia's core features with screenshots and
user-story videos recorded on a made-up demo account, in a separate public repository with
GitHub Pages (this repo stays private), plus a blurb and link for the Projects section of
adamcraigprice.vercel.app. Spec: docs/features/portfolio-showcase.md.
- [x] Demo data: a DEBUG-only `seed_demo` management command that creates `demo@example.com` ("Alex", a co-op student) with fake manual accounts (CAD and USD), several months of statements imported through the real import pipeline, categories and merchant rules, daily/weekly/monthly budgets with rollover, sinking funds and a goal, income periods across a work term and a school term, holdings and contribution room, insight cards; idempotent (`--reset`), refuses without DEBUG; tests
- [x] Screenshots: a Playwright capture script in `scripts/showcase/` that signs in the demo user on the dev server and saves each feature page at deviceScaleFactor 2 (light and dark where useful), with a check that no dev key, real email or long digit run appears in the page text; plus a Plaid Sandbox link and an AI chat and proposal on the DEBUG dev keys
- [x] User-story videos: the five stories in the spec (start of term import, can I spend this, got a co-op job with an AI proposal, where's my money, linking a bank) recorded with Playwright at a steady pace, converted with ffmpeg to MP4 under about 5 MB each with a poster frame and captions
- [x] Showcase page: create the repository (private at first), write `index.html`, a stylesheet and `README.md` (hero, user stories, feature grid, how it's built with an architecture diagram, security and privacy, stack, numbers checked against the repo, "code available on request"), check it in Chromium at phone and desktop widths, push the media
- [x] Website blurb: a one-line, a short (about 50 words) and a long (about 120 words) description with tech tags and the Pages link, matched to the project cards on adamcraigprice.vercel.app
- [x] Optional, ask first: rename the app's header and page titles from "Budget" to "Copia" before the captures, so the screenshots match the page
- [ ] Yours: make the showcase repository public, turn on GitHub Pages (Settings, Pages, deploy from `main`), read the page and send changes, then add the blurb and link to your website

## Milestone 16: More AI providers
Goal: I can use my OpenCode Go subscription for AI, and connecting any provider is one button and a dropdown.
- [x] OpenCode Go as a fourth provider, limited to its zero-retention models (no DeepSeek, never a fallback), with its key check, the session header and the no-training wording updated
- [x] Connect your AI: one button and a provider dropdown on AI settings instead of a box per provider; connected providers listed with Replace and Delete
- [ ] Yours: save your OpenCode Go key on AI settings, then run `check_ai_models --email <you>` (or tell me) so the six model IDs are checked against Go's live list

## Milestone 17: Everyday Copia
Goal: the things I do most days take seconds: catching up a bank Plaid can't read, seeing how I'm doing, finding a purchase, asking why. Spec: docs/features/everyday-copia.md.
- [x] Statement intake: drop, pick or paste files; OFX/QFX/QBO from any bank; the bank and account found from the file (last 4 digits, rows already there, earlier files, the only one it fits) with the reason shown; a new account from the file; guessed columns proven by the running balance
- [x] Closing balances: read from the file or counted forward from the last known one, confirmed on the review, saved as your own and undone with the import
- [x] Catch-up: which accounts depend on statements, how far each is known, the exact dates to download and the steps at BMO, CIBC and Tangerine; the "not updating" banner cut to one line
- [x] Review and recap: rows worth a look first, ready ones folded, a button that says how many; then what the import changed
- [x] Home: one sentence on how you're doing, an ask box, Needs you (accounts to catch up included), coming up, latest transactions, a donut with its table as the legend
- [x] The assistant within reach: Ctrl K palette (go to, find, ask), questions on six pages and beside over-budget rows, follow-ups under an answer, and `add_transaction` for cash
- [x] Transactions: one search box that reads amounts, days, kinds and names; rows under their day; every table readable on a phone; Budgets shows progress first
- [x] Drop a statement on any page, install Copia as an app, reload into sign-in when the session ended; ISSUE-5, 7, 8 and 9
- [ ] Yours: drop one real file from each of your banks (a Quicken/QFX download if they have it) and tell me what reads wrong
- [ ] Yours: add Copia to your phone's Home Screen after the deploy and say how it feels
- [ ] Yours: ask the assistant "I paid $14.50 cash for lunch" with your own key (the new tool was only tried against fake answers here), or run `ai_eval --case cash-lunch`
- [ ] Ask first: a passkey (Face ID, fingerprint) sign-in, so 30 idle minutes on your phone costs a glance instead of a password

## Milestone 18: AI that sets itself up
Goal: adding, switching and using an AI key needs no manual, the assistant can explain the app, and moving money between my own accounts is never taken for pay or spending. From your notes on v1.5 (ISSUE-17, 18, 19).
- [x] Best model by default: every task uses the best model the key in use offers, from the key's own model list; picks per task moved to an Advanced page
- [x] AI settings: saved keys first with what each runs, one press to switch, a button to add each other provider, "Connect and use it" on the key form
- [x] Transfers between your own accounts: opposite amounts in two accounts within 5 days found and asked about in one place (Home, Transactions, suggestions, the import recap), marked in one press, linked by themselves once you've marked the same two sides; never suggested as income
- [x] The chat marks transfers between the accounts you name, searches one account, and always ends with an answer
- [x] The assistant helps with the app: short setup questions answered at once by the app with buttons to the page, longer ones by the AI from the same text; a key typed into the chat is refused and never kept
- [ ] Yours: after the deploy, ask the e-transfer question again with your OpenCode Go key and check Transfers between your accounts (the new tools were only tried against fake answers here), or run `ai_eval --case own-transfers`

## Milestone 19: Used like a real person
Goal: every everyday flow works for someone who isn't technical, on a laptop and on a phone, with a bad connection or a wrong turn. Four testers with their own server and data, fixers, and retests (tickets and the bar they're held to: `.swarm/`; summary: ISSUE-20).
- [x] Sign-up to the first check-in: plain words and a next step on every page, allauth's pages in the app's style, a checklist in the order that works
- [x] Numbers that agree: averages count only covered months, budgets count what was carried in, one way to write dates and money, checked against the database
- [x] Nothing is lost: a form is sent once, typed text survives a dropped connection or a sign-out, an edit from an old tab merges
- [x] Imports: 2,000 rows in 526 queries, an unwanted import leaves nothing, statements pasted without a header row, bank transfers recognized
- [x] The assistant: names in its answers, ready-made answers from Python, short cards that corrections replace, a refused key or used-up limit said with its button
- [x] Phones: Back closes the assistant and the search, bigger press areas, the answer gets the screen
- [ ] Live check of the assistant after the OpenCode Go allowance resets (Dec 26, 12:39 p.m. Toronto): the questions are in the tickets still marked READY_FOR_RETEST; `ai_eval` too
- [ ] Yours, a word each: (1) the "over your plan" card stays quiet until the plan covers half of your spending (`.swarm` ISSUE-504, changes a logged decision); (2) no monthly summary for a first month that starts after the 7th (ISSUE-503, changes a logged decision); (3) a goal started late in the month asks only for a share of the first month (ISSUE-107); (4) "Cash" as a choice when adding a purchase, the account made on first use (ISSUE-323); (5) a default AI limit three times higher (ISSUE-411)
- [ ] Yours: ten minutes on your real phone (Safari or the installed app wasn't tried): open the assistant, press Back, press a transaction, import a file

## Your to-dos
Goal: things only you can do. /build skips these; tick them yourself or tell me when they're done.
- [ ] Yours: read the privacy note at /privacy/ (`templates/users/partials/privacy_note.html`) and send any wording changes
- [ ] Yours: walk the Plaid setup guide at /plaid/guide/ against your real Plaid dashboard (sign-up form, Production access and the Trial plan, rotating a secret) and send what differs
- [ ] Yours: take the guide's 4 screenshots (Plaid sign-up form, the Keys page, the Trial plan request, Bank connections with Production keys and one bank linked), with client ID and secrets cropped out

