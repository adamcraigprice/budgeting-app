# Architecture

<!-- How the app is built right now. Keep it current: update sections in place when things change. -->
Status: planned design. Built so far: preflight gate and venv setup (scripts/), project skeleton
(settings split, custom User, base template, vendored frontend, pytest + ruff), auth (allauth,
invites, TOTP, axes, idle timeout, CSP, production hardening), security foundation (encrypted
field, blind index, key rotation, OwnedModel, scoped mixin and form, AuditEvent + core services,
cross-user URL test), manual accounts (Account, BalanceSnapshot, pages under /banking/),
categories and transactions (Category with defaults, Transaction, MerchantRule, pages under
/categories/ and /transactions/), the import pipeline (ImportGroup, ImportBatch, ImportRow, BMO,
CIBC and Wealthsimple CSV parsers, multi-file upload into one review, column mappings for
unknown layouts, import intelligence: merchant cleanup, built-in and learned rules with confidence,
duplicates, transfer matching, pages under /imports/), the daily cron skeleton (/cron/daily/, job registry, TimeBudget, stale
import purge), budgets (Budget, daily/weekly/monthly views with progress bars, pages under
/budgets/), the charts dashboard (home page, DRF chart endpoints under /insights/api/), the UI
design pass (static/css/app.css, navigation in five sections with tab rows, light/dark themes), BYO Plaid
credentials (PlaidCredentials, PlaidItem, the Bank connections page under /plaid/,
seed_dev_credentials), the Plaid Link flow (link page, token exchange, account mapping, per-item
load accounts and disconnect), transactions sync (cursor sync, Sync now, sync-if-stale from the
dashboard), balances and investments (Plaid balance snapshots, Security, HoldingSnapshot,
InvestmentTransaction, holdings and investment activity on the account page), webhooks and the
Plaid cron job (verified `/plaid/webhook/`, WebhookEvent, the `plaid_sync` daily job), the
reconnect banner (Link update mode at `/plaid/items/<pk>/reconnect/`, a banner on every page), Plaid vs
imported dedupe (`transactions/dedupe.py`, merging a manual account into a Plaid one), FX
(ExchangeRate, `core/fx.py`, the global `fx_rates` cron job, USD converted in budgets, charts
and account pages), the net worth page (`banking/networth.py`, `/net-worth/`, net worth and
allocation chart endpoints), PDF statements (`imports/parsers/pdf.py`, the `pdf_layout`
command), merchant cleanup v2 and e-transfer labels (MerchantLabel, `transactions/labels.py`,
the Labels page under /labels/, the `backfill_merchants` command), the redaction scanner
(`ai/scanner.py`), the AI settings page (AISettings, LLMCredential, `ai/keycheck.py`,
`ai/routing.py`, `ai/data_rules.py`, pages under /ai/), the LLM gateway (`ai/gateway.py`,
`ai/providers/`, `ai/schema.py`, LLMCallLog, AIUsage, the AI activity page at /ai/activity/,
`check_ai_models`), the leak tests (`tests/leak/`, `ai/prompt_data.py`), AI suggestions
(`ai/suggestions.py`, Suggestion, MerchantAlias, the AI suggestions page at /ai/suggestions/,
the `ai_suggestions` cron job), AI rate-limit pacing (`ai/ratelimits.py`, one call per
suggestion batch, the progress bar and auto-resume), AI proposals (`ai/proposals.py`, the
kinds in `ai/kinds/`, opaque refs in `ai/refs.py`, AIProposal, `AuditEvent.proposal`, the propose tools in the chat, pages under /ai/proposals/),
natural-language bundles (ProposalBundle, `planning.plan.compare`: the effect on projected
monthly savings, Confirm all at /ai/proposals/bundles/<pk>/) and "tighten my budget this week"
(`budgets/tighten.py`, the chat's `get_week_tightening` tool), chat rate-limit waits
(PendingTurn, `chat.resume`, `/ai/chat/turns/<pk>/`, `/ai/chat/wait/<turn>/`,
`static/js/chat.js`), the AI eval (`ai/evals/`: `cases.json` and scoring, `chat.dry_run`,
`gateway.model_override`, `manage.py ai_eval`), the runway (`planning/runway.py`, `/planning/runway/`,
the chat's `get_runway` tool), one-off spending and trips (`Transaction.one_off`,
`transactions/oneoffs.py`, the One-off spending page at /transactions/one-offs/, Trip and the
Trips pages at /planning/trips/), term mode (UserSettings and the Settings page at /settings/, Term,
`planning/terms.py`, the Terms pages at /planning/terms/, the chat's `get_terms` tool), rollover
and safe to spend (RolloverEntry, `budgets/rollover.py`, `budgets/signals.py`, the
`settle_rollovers` cron job, the safe-to-spend and set-aside cards on /budgets/ and the dashboard),
sinking funds (SinkingFund, FundAdjustment, `budgets/funds.py`, pages under /budgets/funds/, the
plan's Sinking funds line, the funds' share of safe to spend, the chat's `get_sinking_funds` tool),
recurring detection and the subscription audit (RecurringDismissal, `planning/recurring.py`, the
Recurring & subscriptions page at /planning/recurring/, the dashboard's Subscriptions card, the
chat's `get_subscriptions` tool), the contribution room tracker (ContributionRoom,
`Transaction.registered_flow`, the FHSA settings, `planning/contributions.py` and
`contribution_limits.py`, the Contribution room page at /planning/contributions/, the
dashboard's Contribution room card, the account page's room note, the chat's
`get_contribution_room` tool), goal planning (savings goals as `SinkingFund` kind goal, the
Goals page at /planning/goals/, a Goals line in the plan and safe to spend, the chat's
`get_goals_and_funds` tool replacing `get_sinking_funds`, and the `add_goal`/`update_goal`
propose tools), the scenario simulator (`planning/scenarios.py`, the Scenarios page at
/planning/scenarios/, the chat's `get_scenario` tool with a link to the page), proactive insights
and weekly check-ins (`insights/cards.py`, InsightCard dismissals, `insights/checkins.py`, CheckIn,
`UserSettings.last_checkin_date`, the `weekly_checkin` cron job, the Insights page at /insights/,
the dashboard's top cards and check-in notice, `prompt_data.checkin`), monthly summaries
(`insights/summaries.py`, CheckIn kind monthly, `UserSettings.last_summary_date`, the
`monthly_summary` cron job with a 12-month backfill, `prompt_data.monthly_summary`), the Vercel
deploy config (vercel.json, `scripts/vercel_build.py`, production DatabaseCache; see Deploy), data
export and delete (`users/export.py`, `users/deletion.py`, AccountDeletion, the Your data page at
/settings/data/), the change log (`core/audit_log.py`, `AuditFilterForm`, the page at
/settings/changes/).
Update each section as roadmap tasks land.

## Stack
<!-- Language, framework, database, hosting. One line each, with the reason in decisions.md. -->
- Language: Python 3.13 (`.python-version`; Vercel supports 3.12-3.14, Django 6.1 needs 3.12+)
- Web: Django 6.1 + Django REST Framework 3.18 (JSON endpoints for charts, later webhooks)
- Frontend: server-rendered templates + HTMX 2 + Alpine.js (CSP build, `@alpinejs/csp`), Chart.js
  for graphs, all vendored into `static/vendor/` at pinned versions (no CDNs) by
  `scripts/vendor_assets.sh`. Our own stylesheet `static/css/app.css` (no CSS framework, system
  fonts). Django's built-in CSP.
- Auth: django-allauth 65.20 (email login, mandatory verification, open signup with admin approval)
  + allauth MFA (TOTP + recovery codes), django-axes 8.3 for lockouts (works on Django 6.1)
- Database: SQLite locally and in cloud sessions. Neon Postgres (free) in production, selected by
  `DATABASE_URL` through dj-database-url, with psycopg 3.
- Config: django-environ reads environment variables (`.env` locally). `.env.example` is committed.
- Encryption: `cryptography` (MultiFernet) through `apps/core/crypto.py`, with the in-house
  `EncryptedTextField` and `BlindIndexField` in `apps/core/fields.py` on top of it
- Hosting: Vercel Hobby, Python runtime (WSGI, zero-config Django: Vercel finds `manage.py`,
  serves `WSGI_APPLICATION` and runs collectstatic itself, serving the files from its CDN;
  WhiteNoise's manifest storage names them). Region iad1, next to Neon in AWS us-east-1. Only the
  `production` branch deploys. One daily Vercel cron.
- Background work: none. Work runs in requests, the daily cron and Plaid webhooks.
- Bank data: plaid-python 45.0 behind `apps/plaid_sync/client.py`, read-only products
  (Transactions, Balance, Investments). Sandbox first.
- Statements: per-bank CSV parsers + a generic pdfplumber 0.11 PDF reader, in memory only;
  brokerage activity exports as CSV, HTML tables (`html.parser`) or `.xlsx` (openpyxl 3.1.5)
- AI: provider-agnostic gateway (`apps/ai/gateway.py`). Groq (default) and Cloudflare Workers AI
  through the `openai` 3.37 SDK's OpenAI-compatible API; Anthropic (optional, paid) through the
  official `anthropic` 2.3 SDK. Only `apps/ai/providers/` imports them.
- Tests and lint: pytest + pytest-django, ruff (both configured in `pyproject.toml`)
- Dependencies: pinned in `requirements.txt` (runtime) and `requirements-dev.txt` (tests and lint).
  Vercel installs from `pyproject.toml`'s `[project] dependencies` instead (a pyproject without
  them gives an empty build venv), so that list mirrors `requirements.txt` exactly; a test checks it

## Folder layout
<!-- The top-level folders and what lives in each. -->
```
config/            settings package (base, local, production, test), urls, wsgi
apps/core/         built: crypto (MultiFernet, rotate, blind_index), fields (EncryptedTextField,
                   BlindIndexField), OwnedModel + AuditEvent, audit (Actor, diffs), audit_log + AuditFilterForm (the change log at /settings/changes/), services
                   (audited create/update/delete), OwnedObjectMixin, OwnedModelForm,
                   rotate_encryption_keys, money (Currency, money_field, currency_field),
                   validators (no_account_numbers), the `money` and `signed_money` template filters, TimeBudget
                   (timebudget), the cron job registry (cron) and the /cron/daily/ view,
                   rate limits (ratelimit), the no-store header (middleware), production's
                   log formatter and filter (logs), the 500 handler,
                   navigation (the five sections and their tabs, tabs behind a user flag
                   such as term_mode, theme cookie), the `layout` context
                   processor and the /theme/ view, fx (Bank of Canada USD/CAD rates from
                   Valet: ensure_rates on demand, RateTable, to_cad, the global `fx_rates`
                   cron job), ExchangeRate, dates (one way to write a date), form_errors (plain
                   words for every form's errors), SignInRequired and SentTwice (middleware).
apps/users/        custom User, Invite + services, allauth adapters (approved signup, no 2FA step
                   at sign-in for staff, encrypted MFA, axes username/IP), create_invite
                   command, admin (2FA gate on every page), UserSettings
                   (settings_for, term_mode_on, set_term_mode) and the Settings page at
                   /settings/ (term mode on/off; FHSA details at /settings/fhsa/:
                   set_fhsa_settings), export (the streamed zip of CSVs), deletion
                   (delete_account), forms (DeleteAccountForm: password, plus a 2FA code),
                   AccountDeletion, the Your data pages at /settings/data/
apps/banking/      built: Account, BalanceSnapshot, Security, HoldingSnapshot,
                   InvestmentTransaction, services (accounts, balances, save_security,
                   replace_holdings, can_enter_holdings, manual_security,
                   replace_manual_holdings, save_investment_transaction), account pages at
                   /banking/ (holdings and investment activity on investment accounts; holdings
                   entered by hand at `/banking/accounts/<pk>/holdings/`), merge
                   (a manual account into a Plaid account, `/banking/accounts/<pk>/merge/`),
                   the Cash account made with its first purchase (`banking/cash.py`),
                   networth (summary, over_time, allocation in CAD); a registered account's
                   page notes its type's pooled room (planning.contributions)
apps/transactions/ built: Category (+ defaults copied to every new user by a post_save signal,
                   `seed_default_categories` for older users), Transaction, MerchantRule (learned
                   from recategorizing), manual transfers, rules.py (Categorizer: learned
                   rules, partial matches and built-in keyword rules with a confidence),
                   MerchantLabel + labels.py (counterparty_hash, LabelBook) and label
                   services, MerchantAlias + aliases.py (AliasBook: accepted AI names), the `backfill_merchants` command, the Labels pages at /labels/,
                   dedupe.py (Plaid vs imported duplicates), pages
                   at /categories/ and /transactions/ (htmx row recategorize)
apps/imports/      built: ImportGroup/ImportBatch/ImportRow, parsers/ (CSVLayout for files with
                   a header: BMO bank and credit card, Wealthsimple Cash and investment activity;
                   DebitCreditLayout for headerless CIBC bank and credit card files;
                   mapped.py: MappedLayout from a user's ColumnMapping, Preview of an
                   unknown file with its guessed columns, header blind index; ofx.py: OFX, QFX
                   and QBO from any bank; details.py: a file's bank, account type, last 4 digits
                   and closing balance; pdf.py: PDF statements as lines of
                   cells, PDFLayout), intake (what a dropped file is and whose account it fits),
                   balances (closing balances: stated or counted, save, take back), coverage
                   (accounts that depend on statements, dates to download, bank steps), recap
                   (what an import changed), the `pdf_layout` command (a statement's masked
                   structure), cleaning
                   (identifier stripping, merchant cleanup v2, e-transfers and person-to-person
                   transfers, counterparty extraction), legacy_cleaning (cleanup v1, frozen,
                   for the backfill), intelligence (category suggestions, duplicates, transfer
                   matches), services (create into a group, confirm group, discard, undo,
                   purge, mappings), activity (brokerage activity files: ActivityRow,
                   fingerprint, stage into PendingInvestmentRows, delete_imported for undo),
                   the `purge_stale_imports` cron job (cron.py), pages at
                   /imports/ and /imports/mappings/
apps/plaid_sync/   built: PlaidCredentials, PlaidItem, client (the plaid-python wrapper:
                   validate, remove_item, create_link_token, create_update_link_token,
                   exchange_public_token,
                   get_accounts with cached balances, sync_transactions, get_holdings,
                   get_investment_transactions, get_webhook_verification_key), mapping (Plaid account type/subtype to
                   ours), categories (Plaid's personal finance categories to the default
                   categories), sync (sync_item, sync_stale, is_stale), balances
                   (record_balances), investments (holdings snapshot and investment
                   transactions), webhooks (verify, handle, purge events), cron (the
                   `plaid_sync` daily job; named so it can't shadow the `plaid`
                   package), services (connect,
                   replace keys, check again, revoke items or one item, delete, link token,
                   link item, refresh accounts, reconnect token, finish reconnect), the
                   Bank connections pages, Sync now, the Link and Reconnect pages at
                   /plaid/, the webhook at /plaid/webhook/, context_processors (the
                   reconnect banner), seed_dev_credentials
apps/budgets/      built: Budget, periods (Period choices, Span: the day, Monday-to-Sunday week
                   or month holding a date, convert between period lengths), summary
                   (spending against budgets for a span), tighten (this week's caps per
                   category: usual week, cut, per day left), services, pages at /budgets/,
                   RolloverEntry, rollover (settle, settlements, today_for: safe to spend
                   and the set-aside tally, mark_changed), signals (transaction and
                   category writes mark settled periods for re-settling), cron (the
                   `settle_rollovers` daily job), templates/budgets/partials/
                   safe_to_spend.html, SinkingFund (kind fund|goal) and FundAdjustment, funds
                   (Book: saved so far, cycles, per month/week, still needed this month,
                   status), the Sinking funds pages at
                   /budgets/funds/ and the same views as the Goals pages at /planning/goals/
                   (goal_urls.py, `fund_patterns(prefix, kind)`)
apps/planning/     built: IncomePeriod, RecurringExpense, TuitionYear, schedule (Frequency,
                   payment dates in a span), plan (Planner: a month's income, recurring expenses
                   and budgets on top, left over, 12-month cash flow; `Planner(user,
                   changes)` plans unsaved changes, `compare` sets them against the plan
                   as it is), tax_tables (TaxTable per
                   year: federal, Ontario, CPP/CPP2, EI), netpay (estimate, NetPay: a user's
                   yearly estimates with tuition carried forward), services, pages at
                   /planning/ (the net pay estimate at /planning/net-pay/, tuition at
                   /planning/tuition/), runway (liquid savings, trailing spending, the
                   projection with planned income; the Runway page at /planning/runway/),
                   budget_savings (what a budget saves: the category's recent average
                   vs the budget as an average month, one-offs left out),
                   Trip (the Trips pages at /planning/trips/; every expense in its dates is
                   one-off spending, transactions/oneoffs.py),
                   Term, terms (term mode: a term's plan, savings at its start from the
                   runway, run-out day and weekly allowance; the Terms pages at
                   /planning/terms/, templates in services.create_term_from_template),
                   RecurringDismissal, recurring (detected recurring charges and the
                   subscription audit; the Recurring & subscriptions page at
                   /planning/recurring/ with confirm, dismiss and restore),
                   ContributionRoom, contribution_limits (CRA's yearly TFSA limits, FHSA
                   and RRSP constants), contributions (Book: room per type and year,
                   entered or estimated, contributed, left, warnings; the Contribution room
                   pages at /planning/contributions/).
                   scenarios (the what-if simulator: Lever, simulate against recent spending
                   and the plan, query/page_url; the Scenarios page at /planning/scenarios/,
                   forms.LeverForm and ScenarioInput parse its query string). Goals are
                   `budgets.SinkingFund` rows of kind goal
apps/insights/     built: charts (category breakdown, spending over time, income vs expenses,
                   in Decimal), trends (month over month, week over week, savings rate, top
                   merchants, spending calendar, no-spend and dining-out streaks, month-end
                   projection), serializers, the dashboard at /, the Trends page at /trends/,
                   the net worth page at /net-worth/ and the chart endpoints at
                   /insights/api/; cards (rule-based insight cards, computed per page load),
                   checkins (weekly check-ins: due week, numbers, template and AI text,
                   generate), cron (the `weekly_checkin` daily job), InsightCard (dismissals),
                   summaries (monthly summaries: due months with backfill, numbers,
                   template and AI text, generate), CheckIn, the Insights page at
                   /insights/ and check-in and summary pages under /insights/check-ins/
apps/ai/           built: scanner (redaction scanner, pure Python), AISettings and
                   LLMCredential, keycheck (checks a user's key by listing the provider's
                   models, standard library only), routing (tasks, offered models and
                   defaults per provider, resolve), data_rules (the allowed/never lists and
                   the no-training rule, word for word), services (keys, toggle, models),
                   the AI settings pages at /ai/, gateway (call: route, caps, scanner,
                   pacing, 429 backoff, schema checks, call log, usage), ratelimits (the
                   providers' live rate-limit headers, remembered in the cache per user,
                   provider and model, and how long a call waits), providers/ (adapters:
                   openai_compatible for Groq and Cloudflare, anthropic_messages; the only
                   SDK imports), schema (strict JSON Schema subset checker), LLMCallLog,
                   AIUsage, the AI activity page and monthly limit at /ai/activity/,
                   check_ai_models (DEBUG: routing IDs vs live lists), prompt_data (the
                   AI's view of stored rows: `transaction`, `account`; every prompt builder
                   reads rows through it), suggestions (the AI suggestions queue, run,
                   accept/dismiss), Suggestion, cron (the `ai_suggestions` daily job), the
                   AI suggestions pages at /ai/suggestions/, chat (the read-only chat:
                   TOOLS, run_tool, profile_for, ask, unverified_numbers, tools_for,
                   pick_toolsets, use_tools), toolsets (the tool groups, words, pages,
                   candidates, PROMPT_BUDGET), setup (the "Set up with AI" chat:
                   TOPICS, State, start, move, status, finished), apphelp (help with the
                   app itself), connections (what AI settings says), Conversation,
                   ChatMessage, FinancialProfile, the chat pages at /ai/chat/, the
                   `chat_text` template filter (safe answer formatting), kinds/ (the
                   propose tools, one Kind each: base, planning, budgets, goals, terms,
                   registered, banking, categories, transactions, trips, deletes; KINDS,
                   TOOLS, VERBS, NEVER_AVAILABLE), refs (opaque per-user refs: ref, find),
                   proposals (the lifecycle: draft, save, present, confirm, reject,
                   tweak, expire_stale; bundles: effect, bundle_result, confirm_bundle,
                   reject_bundle, present_bundle), AIProposal, ProposalBundle, the
                   proposal pages at /ai/proposals/ and /ai/proposals/bundles/<pk>/,
                   evals/ (the AI eval: cases.json, 55 natural-language updates with
                   expected proposals, 10 of them scripted setup chats; load, seeded,
                   run, score, check_case), ai_eval (DEBUG: the scorecard command)
templates/         base layout + per-app templates; HTMX partials in templates/<app>/partials/;
                   allauth/layouts/base.html puts allauth's pages inside our layout,
                   allauth/layouts/entrance.html makes sign-in pages a centred card and
                   allauth/elements/button.html gives allauth's buttons our classes
static/vendor/     pinned htmx, alpine, chart.js
static/css/        app.css: the one stylesheet (tokens, layout, components)
static/js/         our own scripts: Alpine components (layout.js: the account and More
                   menus, tables as lists on phones; imports.js: drop, pick or paste statements
                   and the review's buttons; drop.js: a file dropped on any page; palette.js:
                   the Ctrl K palette; charts.js: the dashboard charts; plaid_link.js:
                   the Link and Reconnect pages' token, Plaid Link and exchange steps;
                   chat.js: the chat's rate-limit notice and countdown, the question shown at
                   once, ask buttons; dock.js: the assistant panel)
static/icons/      the app's icon (icon.svg) and the PNG sizes the manifest names
tests/             cross-cutting tests: cross-user access matrix, design rules (no inline
                   styles or scripts in templates, WCAG contrast of every colour token),
                   no global keys (test_no_global_keys.py), import guards
                   (test_import_guards.py: only apps/ai/providers/ imports an LLM SDK), LLM leak
                   tests (tests/leak/: salted fake statements and Plaid payloads in
                   statements.py and fixtures/, test_leaks.py)
                   (app-level tests live in apps/<app>/tests/)
tests/testapp/     test-settings-only app (Note, Folder, views, urls) that exercises apps/core;
                   no migrations, so the test database creates its tables directly
scripts/           preflight.sh (the gate), setup_venv.sh (creates .venv, installs requirements),
                   vendor_assets.sh (pins and vendors htmx/Alpine/Chart.js from npm),
                   vercel_build.py (Vercel's build step: migrate + createcachetable on the
                   direct URL, production builds only)
conftest.py        clears the cache around every test (allauth rate limits live there),
                   blocks Plaid calls (plaid_sync.client._api raises) and Bank of Canada
                   calls (core.fx._get raises), LLM key checks (ai.keycheck._get raises) and
                   LLM calls (ai.providers._http_client raises);
                   `valet_down` and `usd_rates` fixtures
manage.py          defaults to config.settings.local
pyproject.toml     pytest and ruff settings, Vercel's build hook (`[tool.vercel.scripts] build`)
docs/              project memory
.swarm/            the UX test loop: RUBRIC.md (the bar), WORKERS.md (how workers share the repo),
                   issues/ (a ticket each, with steps, cause, fix and retest)
vercel.json        region, production-branch-only deploys, the WSGI function (300s, tests and
                   docs excluded from the bundle), the daily cron
```

## Data model
<!-- Main entities, their key fields, and how they relate. -->
Every user-owned model extends `OwnedModel` (UUID primary key, `user` FK, created/updated).
(enc) marks an encrypted field. Money is `Decimal` (14 digits, 2 places) and negative means money
out. Every amount carries a currency code (CAD or USD).

- **core**: `AuditEvent` (built, an `OwnedModel`: actor_type user|ai|system, action
  create|update|delete or an app-specific verb, object_type `app.model`, object_id, `changes` JSON
  `{field: {old, new}}` with encrypted and blind-index fields as `{changed: true}` only;
  proposal: the confirmed `ai.AIProposal` behind an AI write, set null if it goes). `ExchangeRate` (built: date unique, rate CAD per USD
  (6 places), source "boc", created/updated; global, not user-owned, written only by `core.fx`
  with no audit trail; business days only).
- **users**: `User` (built: custom, UUID primary key, unique email stored lowercase, no username;
  approval approved|pending (default approved; a sign-up without an invite is saved pending and
  inactive), approval_decided_at and approval_decided_by (self FK, set null), all read-only in
  the admin; `apps/users/models.py`). `UserSettings` (built: an `OwnedModel`, one per user, created on the
  first save; without a row the defaults apply. term_mode (default off), fhsa_opened_year
  (2023-2100, optional) and fhsa_contributed_before (CAD, optional: FHSA contributions before
  the app's records) and last_checkin_date (not editable: the Sunday ending the latest week the
  cron checked in on, written or skipped) are built; the check-ins' time zone (America/Toronto)
  and week start (Monday) are code constants (`insights/checkins.py`); last_summary_date (not
  editable: the last day of the latest month the cron summarized, written or skipped); checklist_dismissed (default off: hides the dashboard's getting-started checklist); the AI toggle and model choices live in `ai.AISettings`). `Invite` (built: UUID,
  SHA-256 `code_hash` unique, created_by, created_at, expires_at, used_by one-to-one, used_at).
  `AccountDeletion` (built: not user-owned; UUID, deleted_at, rows_deleted, plaid_items: the
  only trace an account delete leaves, with nothing that identifies the person; not in the admin).
  allauth adds `EmailAddress` and `Authenticator` (MFA data encrypted by our adapter), axes adds
  `AccessAttempt`/`AccessLog`.
- **banking**: `Account` (built: source manual|plaid, name (enc), last4 (enc, exactly 4 digits),
  notes (enc), type chequing|savings|credit_card|line_of_credit|loan|tfsa|fhsa|rrsp|
  non_registered|other, `group` property cash|registered|non_registered|debt derived from type
  (other is cash), currency, institution_name, include_in_net_worth, archived, plaid_item
  (nullable FK, SET_NULL: a disconnected item leaves its accounts and history, unlinked) and
  plaid_account_id, unique per item; a Plaid account's currency can't be edited). `BalanceSnapshot` (built: account, date, balance,
  currency copied from the account, source; unique per account per date). Debt balances are the
  positive amount owed. `Account.objects.with_latest_balance()` annotates the newest snapshot.
  Plaid writes the day's snapshot with source plaid. `INVESTMENT_GROUPS` (registered,
  non-registered) are the groups whose accounts show holdings and investment activity.
  `Security` (built: owned per user, plaid_security_id unique per user, name and ticker with
  identifiers stripped, type equity|etf|mutual_fund|fixed_income|cash|crypto|derivative|other,
  is_cash_equivalent; never ISIN, CUSIP or SEDOL). A security entered by hand has
  `plaid_security_id` `manual:<random hex>` (`Security.is_manual`); `manual_security` reuses the
  user's security with the same ticker (any case), or the same name when there's no ticker,
  preferring a Plaid one, which it leaves as Plaid described it. `HoldingSnapshot` (built: account,
  date, security, quantity and price (24 digits, 8 places; price nullable), value (money), currency
  of the holding, which can differ from the account's; source plaid|manual|derived; book_cost
  (nullable money, what the quantity held cost: average cost for derived holdings, Plaid's
  `cost_basis` summed over lots for Plaid's, None when any lot lacks one); unique per account,
  date and security; a refresh the same day replaces that day's rows, whoever saved them, so
  Plaid's holdings win over a hand-entered day). Holdings by hand (`HoldingsEdit`,
  `HoldingRowFormSet`): allowed on an active investment account unless its Plaid item's
  `holdings_status` is ok; an "as of" date (not in the future) and rows of name, ticker, type,
  quantity, price, value and currency (value defaults to quantity × price, a cash row's quantity
  to its value; a blank row is removed); saving replaces that date's snapshot, no rows removes it.
  The form starts from the newest snapshot on or before `?date=`. The account page labels a
  hand-entered snapshot and shows the newest balance less the holdings (`views.unallocated`, in
  the account's currency, USD holdings of a CAD account at the snapshot's rate) as cash or
  holdings not listed. Allocation needs no change: it reads each account's newest snapshot.
  Derived holdings (`banking/derive.py`, built): `replay` runs over an account's imported ledger
  rows only (`import:` keys; Plaid's rows are left out so one trade never counts twice), per
  security, by date with inflows first on a day: buys add shares and the cash paid, sells and
  transfers out remove shares at average cost, transfers in add shares at no cost (reported),
  splits (transfer with subtype split|spinoff and no cash) keep total cost and scale the last
  trade price, the `SPINOFFS` table (TRP→SOBO) moves part of the parent's cost to the child;
  cash is the sum of amounts per currency. It returns positions, cash and `issues` (oversells,
  no-cost transfers in, positions below zero, no trade price, cash below zero). `rebuild`
  (called by `activity.confirm` and `activity.delete_imported` on undo, skipped unless
  `can_enter_holdings`) writes one snapshot dated the last activity, source derived, each
  security at quantity × last trade price (book cost when there's no price) with `book_cost`, a
  cash row per currency on a `manual:cash-<currency>` security, and deletes older derived days.
  The account page labels a derived snapshot, shows a book cost column and re-runs `replay` to
  list its issues. Investment returns (`banking/returns.py`, built, computed per page view, no
  model; docs/features/investment-returns.md): `account_return(account)` values the account at
  its newest balance or holdings date (a balance wins a tie) in CAD, starts at its earliest
  balance or snapshot (the opening value; activity up to that day is inside it) or, with only one
  value, at its first activity assuming it was empty (noted), and counts flows after the start
  up to the value date: ledger cash rows with subtype contribution|deposit (or
  `is_contribution`) in, withdrawal out, transfers by their cash amount or shares × price (no
  price: noted, left out; splits skipped), and for a TFSA, FHSA or RRSP its transactions'
  `registered_flow` before the ledger's first row. Dividends and interest (`income`) and fee rows
  (`costs`) are shown, not flows. Gain = value − (opening + deposits − withdrawals); `annual` is
  `xirr()` (Decimal bisection, −99% to 1,000%, same-day flows summed) once the span is 365 days.
  A non-registered account with neither flows nor a ledger, or one value and no activity, has
  `missing` set. `for_user(user)` gives every active investment account (sorted by name in
  Python) and a `Total` pooling them into one XIRR. Shown on the account page (Returns card, a
  per-holding Gain column from `book_cost`, cash excluded) and the Returns tab (`InvestmentReturns`,
  `/banking/accounts/returns/`, URL name `investment_returns`, page key `returns`), and in the
  chat through `get_investment_returns` (`prompt_data.investment_returns`). `InvestmentTransaction` (built: account,
  plaid_investment_transaction_id unique per account, date, security (nullable, set null), type
  buy|sell|cash|fee|transfer|cancel, Plaid's subtype, quantity, price, amount (cash effect,
  negative is cash out: a buy), fees, currency, description (enc, identifiers stripped),
  is_contribution: a cash contribution or deposit into a registered account; import_batch
  (nullable FK to the activity ImportBatch that created it, set null; Plaid rows have none, and
  an imported row's plaid_investment_transaction_id is `import:<sha256>` from
  `imports.activity.fingerprint` over brokerage, date, settlement date, symbol, quantity, price,
  amount, type and subtype, plus `#n` for the nth identical row in one file after the first, so
  two equal fills are both kept); never counted in
  budgets or charts; `planning.contributions` counts it, and cash rows of subtype withdrawal, toward
  contribution room).
- **transactions**: `Category` (built: name unique per user ignoring case, kind
  expense|income|transfer, optional parent one level deep with the same kind, color from a fixed
  10-name palette, archived; 22 defaults copied to every new user, audited as system).
  `Transaction` (built: account, date, amount (negative is money out), currency copied from the
  account, merchant_name (cleaned, plaintext, no account numbers), merchant_key (casefolded,
  spaces collapsed, set on save), raw_description (enc, identifiers stripped before storing; empty
  for manual rows), description_hash (blind index), counterparty_hash (built: blind index of an
  e-transfer's or person-to-person transfer's counterparty name, purpose
  `transaction.counterparty`; empty for other rows), category (null is uncategorized),
  category_source user|learned|rule|plaid|ai, confidence, kind expense|income|transfer|investment
  (follows the category's kind, or the sign when uncategorized), transfer_pair (one-to-one self,
  both halves point at each other; a pair the user said isn't one is a `TransferDismissal`
  (money_out, money_in, migration 0008)), source manual|import|plaid, notes (enc),
  `import_batch` (built: FK, cascade, so undo and batch deletion remove imported rows),
  `plaid_transaction_id` (built: Plaid's ID for a synced row, unique per account when set; a
  pending row takes its posted ID) and `pending` (built: the bank hasn't posted it yet; pending
  rows count in budgets and charts), `registered_flow` (built: contribution|withdrawal|none, not
  editable in forms: set on every save by `auto_registered_flow` (in a TFSA, FHSA or RRSP money
  in is a contribution and out a withdrawal, except income-category rows and transfers linked
  to an account of the same type; every other account's rows are none) unless
  `registered_flow_set_by_user`), `one_off` (built: auto|yes|no, the user's say on whether the
  row is one-off spending, left out of forecasts; on both transaction forms and its own page;
  whether an auto row is one-off is computed by `transactions/oneoffs.py`, never stored). An imported row merged with its Plaid duplicate becomes
  source plaid with no `import_batch`. Contributions from Plaid investment accounts are
  `InvestmentTransaction.is_contribution`; every other row's is its `registered_flow`.
  `MerchantRule` (built: merchant_key unique per user, category, source learned|default|ai; only
  learned rules and accepted AI suggestions (source ai, never over a learned one) are stored:
  built-in keyword rules live in code, `transactions/rules.py`). `MerchantAlias` (built: an
  accepted AI merchant name: merchant_key of the cleaned name, unique per user, and the name
  shown instead; applied to later imported and synced rows before the rules). `MerchantLabel` (built: the
  user's label for an e-transfer counterparty, e.g. "Rent" (plaintext, 100 characters, no account
  numbers), and counterparty_hash, the same blind index as `Transaction.counterparty_hash`, unique
  per user; the person's name is never stored).
- **imports**: `ImportGroup` (built: the files uploaded together and reviewed on one page; owner
  and timestamps only). `ImportBatch` (built: group, account, parser
  bmo_bank|bmo_credit_card|cibc_bank|cibc_credit_card|wealthsimple_cash|wealthsimple_investment|
  bmo_pdf|cibc_pdf|wealthsimple_pdf|pdf_statement|column_mapping|wealthsimple_activity|
  qtrade_activity|disnat_activity|ofx, bank_name (the bank an OFX file or PDF names, else empty),
  last4 (enc, nullable: the file's own number while it waits for review; kept after confirming only
  when this import saved it on the account, so undo can take it back), covers_to (the last day the
  file says it covers),
  kind transactions|activity (default transactions), mapping (nullable FK, set null),
  opened_account (migration imports 0012: this upload opened its account, so the account goes when
  the file is discarded or undone and nothing else is in it),
  closing_balance and closing_date (from the file, or as confirmed), balance_snapshot (the
  balance confirming it added, nullable, set null), file SHA-256, status parsed|committed|undone|discarded,
  row/skipped/committed counts, first and last date, committed_at, undone_at).
  `PendingInvestmentRow` (built, Milestone 12: an activity batch's row waiting for review: batch,
  position, date, settlement_date, type (InvestmentType), subtype, symbol and name (identifiers
  stripped), quantity, price, amount (cash effect, negative is cash out), fees, currency,
  description (enc, identifiers stripped), fingerprint, is_duplicate (the fingerprint is already in
  the account's ledger), is_contribution (a positive cash contribution or
  deposit in a registered account); bulk-created by `activity.stage` (investment accounts only,
  3,000 rows at most, CAD and USD rows only; refused for an account whose Plaid item provides
  holdings or that already has Plaid investment rows, which would count twice), deleted on confirm, discard and by the 7-day purge like ImportRow;
  `is_withdrawal` (property) marks cash taken out of a registered account). `activity.confirm`
  saves the rows as `InvestmentTransaction`s (Plaid ID column = fingerprint, `import_batch` set,
  security from `activity.SecurityBook`), skipping unticked rows and any fingerprint already in
  the account's ledger. Each row is `full_clean`ed without its foreign keys and uniqueness (all
  already the user's), then the rows go in with `bulk_create` and their create events with
  `audit.record_many`, so 3,000 rows take a few queries. Undo of an activity batch deletes its investment transactions
  (`InvestmentTransaction.import_batch`).
  `ImportRow` (built: batch, position, date, amount, raw_description (enc, identifiers stripped),
  description_hash (same blind index as Transaction's), cleaned merchant, suggested category with
  its category_source and confidence, duplicate_of (Transaction) or duplicate_of_row (a pending
  row in the same account), transfer_match (Transaction) or transfer_match_row (a row of another
  file in the same review; both rows point at each other), all nullable with set null;
  ai_checked (the AI looked at it), ai_category (nullable, set null) and ai_merchant_name, the
  AI's suggestion beside the rule's; rows are
  deleted on confirm or discard, and the daily cron discards batches left waiting for review for
  7 days, deleting their rows).
  `ColumnMapping` (built: has_header, header_hash (blind index of the normalised header, empty
  when there's none; unique per user among header mappings), column_names (enc, JSON list: the
  file's header with identifiers stripped, or the names the user typed), column_count, 0-based
  date/description/amount/debit/credit/currency/balance column indexes, date_format from a fixed list,
  amount_style negative_out|positive_out|debit_credit; `clean()` holds every rule).
- **plaid_sync**: `PlaidCredentials` (built: environment sandbox|production, one per user per
  environment, client_id (enc), secret (enc), `client_id_hint`/`secret_hint` properties (last 4
  only, computed), status connected|invalid|sandbox_only, validated_at). `PlaidItem` (built:
  credentials FK with RESTRICT, so keys can't be deleted while items hold tokens but deleting the
  user removes both; item_id unique, access_token (enc), institution_id, institution_name,
  status ok|login_required|pending_expiration|revoked|error, products (JSON list Plaid granted),
  consent_expires_at, transactions_cursor (saved after every page), pagination_cursor (where the
  current run of pages started, for Plaid's restart), last_synced_at, sync_pending (true from
  linking until a sync ends with Plaid's full history), investments_synced_through (the end of
  the last investment transactions range read in full), sync_requested_at (set by a new-data
  webhook, so the item is due; a sync that catches up clears it), transactions_updated_at,
  transactions_update_failed_at, investments_updated_at, investments_update_failed_at (Plaid's
  last successful and failed update from the bank per product, from /item/get on each sync;
  migration 0007), institution_checked_at, institution_update_success (Decimal 0-1, 3 places),
  institution_update_status (HEALTHY|DEGRADED|DOWN), institution_refresh_interval
  (NORMAL|DELAYED|STOPPED) (Plaid's bank-wide transaction-update health from
  /institutions/get_by_id, saved on all of the user's items at that bank; migration 0008); its accounts are
  `banking.Account`s with `plaid_item` set). `WebhookEvent` (built: item (cascade), webhook_type,
  webhook_code, error_code (Plaid's code only), processed_at; verified webhooks only, never the
  body; purged after 90 days by the daily cron).
- **budgets**: `Budget` (built: category (an expense category, cascade; one budget per
  category), period daily|weekly|monthly, amount in CAD (at least 0.01), start_date (default
  today), optional end_date, rollover_mode none|carry_forward|to_savings (default none),
  rollover_since (not editable: the first day of the period in which the mode or period length
  last changed; empty with no rollover), resettle_from (not editable: the earliest transaction
  date changed in a settled period since the last settle)). `RolloverEntry` (built: budget
  (cascade), run_start (the budget's rollover_since when settled; carry flows only within a
  run), period, period_start (unique per budget), period_end, mode, budgeted (the amount when
  first settled), carried_in, spent (net, never below 0), carried_out (carry_forward: budgeted +
  carried_in − spent, either sign; else 0), set_aside (to_savings: the leftover, never below 0;
  else 0), unconverted (USD rows with no rate), settled_at). `SinkingFund` (built: name (enc), target_amount in CAD (at least 0.01),
  start_date (default today; the even path starts here), target_date (not before the start),
  frequency once|monthly|quarterly|half_yearly|yearly (a repeating fund's date moves on by 1, 3,
  6 or 12 months, on the original day), account (nullable FK, set null; not a debt account; the
  owner's own), starting_amount (CAD, default 0; used only without an account), archived,
  kind fund|goal (not editable in forms, default fund; migration budgets 0004): a savings goal
  is a row of kind goal, one-off only (`clean` refuses a repeating goal), with its own pages
  at /planning/goals/; `get_absolute_url` and the `*_url` properties follow the kind).
  `FundAdjustment` (built: fund (cascade), date (not in the future, not before the fund's
  start), amount (signed: "Add to fund" positive, "Take out" negative, never more than the fund
  holds); only for funds with no linked account; nothing moves money). Saved so far, required
  amounts and status are computed on the fly (`budgets/funds.py`), never stored.
- **planning**: `IncomePeriod` (built: label (enc), kind salary|coop|side|one_off|other, amount
  per payment in CAD (at least 0.01), basis gross|net (default net), frequency
  once|weekly|biweekly|semimonthly|monthly|quarterly|yearly, start date (first payment), optional end date
  (included), source user|ai, term (nullable FK, set null; the owner's own term)).
  `RecurringExpense` (built: label (enc), amount per payment in CAD, frequency, start/end dates,
  optional expense category (set null when deleted), merchant (enc, optional), is_subscription,
  source detected (confirmed from a detected candidate)|user|ai, term like IncomePeriod's).
  `ContributionRoom` (built: kind tfsa|fhsa|rrsp, year 2009-2100 (FHSA from 2023), room in CAD
  (may be negative: a carried excess), note (enc, optional); one per user, kind and year; CRA's
  figure, which always wins over the estimate).
  `RecurringDismissal` (built: merchant_key (the casefolded cleaned merchant, plaintext like
  `Transaction.merchant_key`), merchant_name (as shown), unique per user: a detected recurring
  charge the user dismissed, not offered again until restored). Detected candidates are
  computed on the fly, never stored.
  Payment dates: weekly and every 2 weeks step from the start date; monthly on its day (last
  day of a shorter month); twice a month on its day and 15 days from it; every 3 months on its
  day in its month and every third month after; yearly on its date.
  The monthly plan counts every payment dated in the month, adds each top-level budget minus
  the recurring expenses in its category or subcategories (never below 0), and counts gross
  income after its estimated deductions. `TuitionYear` (built: year (2000-2100, one per user),
  eligible tuition in CAD (T2202), optional carried_forward (unused federal tuition from the
  notice of assessment; overrides what the estimate carries in)).
  Net pay estimate (`netpay.py`, an estimate, labelled as one): each calendar year's gross income
  periods are taxed together on what they pay that year (not annualized like payroll), and each
  payment's net is its gross times the year's net-to-gross ratio. Employee CPP (base 4.95% as a
  credit, first additional 1% and CPP2 deducted from income) and EI; federal brackets, basic
  personal amount (shrinking between the 4th and 5th bracket starts), Canada employment amount,
  CPP/EI credits at the lowest rate, then tuition (claimed up to nil federal tax, the rest carried
  forward); Ontario brackets, BPA and CPP/EI credits, surtax, the Ontario tax reduction (twice the
  basic amount less Ontario tax) and the Health Premium. No Ontario tuition credit (ended 2017).
  Side income is taxed like a job; net income periods aren't added in. Tables in `tax_tables.py`
  (2025, 2026); a later year uses the latest table and says so. Each amount rounds to the cent
  once, at the end. `Trip` (built: name (enc, `no_account_numbers`), start and end dates (both
  included, end not before start, at most `MAX_TRIP_DAYS` 90 days); audited
  `services.create_trip`/`update_trip`/`delete_trip`; pages under /planning/trips/ (Planning →
  Trips: the list with each trip's one-off total, add, edit, delete); deleting one only puts its
  expenses back on the automatic rule; overlapping trips are allowed). `Term` (built: kind coop|school, name (enc),
  start and end dates (both required, included); deleting one leaves its items, unlinked). A
  term is a layer over the plan: its plan (`terms.py`, computed on the fly) counts every income
  period, recurring expense and budget paid in its dates, linked or not, month by month (budgets
  prorated by days; gross pay after `NetPay`), from tomorrow for a term under way. Savings at
  its start are the runway's with-income projection on the day before (one-offs left out of
  its average unless `?one_offs=include`; `TermPlan.one_offs` is set when that average is used) (today's liquid savings
  for a term under way, none for a past term or past the 60-month horizon); from there the
  term's own left over moves them, evenly within each month, giving the end balance or the
  run-out day. A school term's weekly allowance is (savings at start + income − recurring
  expenses) × 7 / days; it shows the co-op term that ended last before it. Term mode off
  (`UserSettings.term_mode`) hides the Terms menu item, the item forms' term field and the
  chat's `get_terms` tool; terms and links stay and no number changes. Savings goals are
  `budgets.SinkingFund` rows of kind goal (see budgets), not a separate model.
  Scenarios are computed on the fly, not stored (`scenarios.py`): up to 8 levers (set a
  top-level expense category to $X a week or month, cut it by a %, a habit of times a week x
  cost each, defaulting to the category's average purchase; add a recurring expense, a one-off
  on a date, cancel a recurring expense from a date; add income, or change/stop one income
  period or all of them from a date, optionally until a date, keeping the old paydays) over the
  next 3, 6 or 12 full months from the 1st of next month. Two baselines side by side: recent
  spending (planned income less the runway's 3-month trailing average, a category lever
  replacing that category's own average from `category_stats(..., exclude=)` with the same
  one-offs left out, recurring changes added) and the plan
  (`plan.compare(..., start=)`, category levers as edited or new budgets; a cut on an
  unbudgeted category leaves the plan alone, with a note). The page's GET query
  (`months`, `l0-kind`, `l0-category`, ...) is the scenario; `scenarios.query` writes it.
  Runway (`runway.py`, computed on the fly, nothing stored): liquid savings are the cash-group
  accounts counted in net worth at today's value (`networth.summary`) less credit card balances
  owed; TFSA and non-registered accounts give a second figure, FHSA and RRSP never count, lines
  of credit and loans aren't subtracted. Current spending averages net expense spending (as
  budgets and charts count it, one-offs left out unless `?one_offs=include`; `Spending.one_offs`
  is the `LeftOut` of the counted months) over the last 3, 6 or 12 full months (`?months=`,
  default 3; the months links keep the switch),
  counting only months the transactions cover (first transaction by the 7th, newest from the
  last 7 days). The projection runs from tomorrow for 60 months: this month's remaining days
  (spending prorated, only income paid after today), then each month's planned income (income
  periods, gross after `NetPay`) less the average; recurring expenses and budgets aren't added.
  The balance falls evenly within a month, so `Outcome` gives the run-out day and months to one
  decimal (days / (365/12)), or "lasts" past 60 months; with planned income, with none, and
  counting investments. The page shows the three figures, the accounts, the months averaged and
  the first 12 months (to the run-out month).
- **insights**: `InsightCard` (built: a dismissal only; kind budget_pace|category_up|projection|
  recurring|goal_behind|room|good_news|reconnect, period_key (the card's period plus what it's
  about: a budget's or fund's id, or a keyed hash of a category or merchant name), dismissed_at;
  unique per user, kind and key). Cards themselves are computed on the fly. `CheckIn` (built:
  kind weekly|monthly (a monthly summary covers a calendar month), period_start and period_end, numbers
  (enc, JSON: every figure as text, plus the week's cards with their texts; a summary's
  holds goal, fund and merchant names for the user), text (enc),
  written_by template|ai, read_at; unique per user, kind and period start; kept until the user
  deletes it).
- **ai**: `LLMCredential` (built: provider groq|cloudflare|anthropic|opencode_go (migration
  0013), unique per user, api_key (enc), account_id (enc, Cloudflare only, required there), `api_key_hint`/`account_id_hint`
  (last 4, computed), status connected|invalid (invalid is set later by the gateway; a key the
  provider rejects is never saved), validated_at, offered_models (the app's model IDs the key's
  own model list had when it was checked, null when not known; migration 0014)). `AISettings` (built: one per user, created on
  the first save; enabled (default false), provider (the default provider, groq), task_models
  JSON `{task: "provider:model id"}`, only the user's own picks from the Advanced page;
  monthly_token_cap (default 3,000,000); `model_for(task)`). `Conversation` (built: title (enc,
  the first question's first 60 characters), ordered by updated_at; kept until the user deletes
  it; kind chat|setup (default chat) and setup_state (enc JSON `ai.setup.State`: topic, since,
  done, skipped; empty for a chat), migration 0011) and `ChatMessage` (built: conversation, role user|assistant, content (enc), tokens in/out,
  tools_used (labels; a dict with links for scenarios and app help, `instant` when the app answered
  without the AI: `by_app`), toolsets (keys the turn used, migration 0010), unverified_numbers,
  investment_note; only answered turns are saved). `AIProposal` (built: conversation and the answer message it
  came with (both set null), tool name, verb add|set|update|end|delete (from the tool name;
  migration 0009 filled existing rows), summary (enc), args (enc, JSON of the model field values:
  money and dates as text, a category by id), preview (enc, JSON `{rows, months, notes}`), status
  pending|confirmed|rejected|expired, tweaked, decided_at, applied (`[{type, id, action}]`),
  bundle (required, cascade)). `ProposalBundle` (built: one chat answer's proposals, decided
  together; conversation and message (both set null), effect (enc, JSON `{rows, months:
  [[month, now, with, change]], notes}`: the effect on projected monthly savings, stored when
  saved and again when confirmed); status comes from its proposals).
  `LLMCallLog` (built: provider, model, task, status ok|blocked|over_cap|rate_limited|error,
  blocked_kinds (scanner kinds, comma-separated), error code, redacted payload and response
  (enc; empty for blocked calls), tokens in/out, latency_ms, fallback_from (the provider whose
  daily limit sent the call here, blank otherwise); written only by the gateway).
  `AIUsage` (built: month (first day), tokens in and out, requests; unique per user and month).
  `Suggestion` (built: the AI's suggestion for a saved transaction, one-to-one, cascade;
  category (nullable, set null), merchant_name, status pending|accepted|dismissed|empty; a
  transaction without one is still queued; written by the system, not audited; accepting is).
  `FinancialProfile` (built: one per user, content (enc, the profile JSON), fingerprint,
  built_at). `PendingTurn` (built: a chat turn waiting between requests on a rate limit;
  conversation (null for a new chat's first question, cascade), question (enc), state (enc, JSON:
  today, messages sent so far with tool calls and answers, texts, tools_used, drafts as
  `proposals.dump_draft`, tokens, rounds), resume_at, reason, lease_until; deleted when the turn
  is answered, fails or is cancelled).

## Key patterns
<!-- How things are done here: e.g. how routes are structured, how state is managed,
     how errors are handled. Point at an example file for each. -->
Planned patterns get an example file path once they're built.
- **Dev environment:** `scripts/setup_venv.sh` creates `.venv` with `uv venv --python 3.13` if it's
  missing, runs ensurepip, and installs `requirements.txt` and `requirements-dev.txt` (whichever
  exist) through `.venv/bin/python -m pip` when their SHA-256 differs from `.venv/.requirements.sha256`.
  The SessionStart hook in `.claude/settings.json` runs it every session, so cloud sessions get a
  venv automatically. It always exits 0; preflight is what fails on a missing venv.
- **Preflight gate:** `scripts/preflight.sh` (tests: `tests/test_preflight.py`) prints PASS/FAIL/SKIP
  per check and exits non-zero on any FAIL. It never echoes secret values: secrets reach Python
  through the environment and curl through a config on stdin, never through arguments. It parses
  `.env` as `KEY=VALUE` lines (never sources it), and variables already in the environment win; Claude
  never opens `.env`. Checks:
  - Python 3.12+ (`.venv/bin/python` when present), and venv active or `.venv` present.
  - `.env` present and gitignored. When `.env` is absent (cloud sessions, Vercel): SKIP if the
    required variables are in the environment, FAIL naming the missing ones otherwise.
  - `DJANGO_SECRET_KEY`, `FIELD_ENCRYPTION_KEY`, `BLIND_INDEX_KEY` and `DATABASE_URL` are set,
    every key in `FIELD_ENCRYPTION_KEY` is a valid Fernet key (standard library check, no
    dependency), and `BLIND_INDEX_KEY` has at least 32 characters.
  - Postgres is reachable (TCP connect to the URL's host) if `DATABASE_URL` is postgres; SKIP for
    SQLite.
  - Plaid keys are valid via POST `https://{PLAID_ENV}.plaid.com/institutions/get` (sandbox by
    default).
  - LLM keys are valid: Groq via GET https://api.groq.com/openai/v1/models, Cloudflare via the
    account's Workers AI models search endpoint, Anthropic via GET https://api.anthropic.com/v1/models.
  - Each provider is SKIP when none of its variables are set and FAIL when only some are. An
    unreachable host is SKIP "unreachable, key not tested", never reported as an invalid key; HTTP
    400/401/403 is FAIL.
  - Once `manage.py` exists: `manage.py check`, `makemigrations --check --dry-run`,
    `migrate --check`.
- **Auth:** `SignInRequiredMiddleware` (`core/middleware.py`, a subclass of Django's
  `LoginRequiredMiddleware`: a form sent after the session ended says so on the sign-in page and comes
  back to its own page) makes every view private; a public view needs
  `@login_not_required` (allauth's own views have it; example: `apps/users/views.py`). Signup is
  open to anyone (`ApprovalAccountAdapter` in `apps/users/adapters.py`). `save_user` saves the
  account pending and inactive unless `request.session["invite_id"]` names an invite that
  `services.redeem_invite` redeems in the same transaction, which makes it approved and active
  (an invite is approval in advance); `/invite/<code>/` sets it and shows the privacy note with a
  "Create your account" link to signup (see Friend onboarding). A pending account still confirms
  its email: the adapter's `pre_login` lets an unconfirmed one through to allauth's verification
  stage (which sends the email) and sends a confirmed one to `/signup/pending/` (`SignupPending`,
  public and static). The adapter's `login` never starts a session for a pending (checked first, so
  ticking "active" by hand doesn't open it; the admin makes `is_active` read-only while pending)
  or inactive account, so the login allauth resumes after confirmation lands there too. Approval (`users/services.py`,
  `users/signals.py`): allauth's `email_confirmed` signal for a pending user calls
  `notify_admins_of_signup`, which emails every active staff superuser with an email
  (`review_admins`) a branded "New sign-up waiting for approval" (`templates/users/email/`)
  with their own link to `/signup/review/<token>/` (`SignupReview`: `@login_not_required`,
  `never_cache`, the `signup_review` rate per IP before the token is read). The token is a
  `TimestampSigner` (salt `users.signup_review`, 7 days) over the user id, their approval
  value when signed and the recipient admin's id, so nothing is stored and every link stops
  working once anyone decides; a bad or expired token, or one sent to an admin who is no longer
  an active staff superuser (`reviewer_by_id`), is the plain 404, a decided one says only
  "already approved" or "no longer waiting". GET only shows the email and sign-up time; the
  Approve/Decline POST calls `approve_signup` (a conditional `UPDATE ... WHERE approval =
  pending`: active, approved, `approval_decided_at`, `approval_decided_by` = the link's admin, an `approve_signup` AuditEvent as system, then "Your account
  is ready" with a sign-in link) or `decline_signup` (locks the row while pending, then
  `deletion.delete_unapproved`, the same `erase` as an account delete minus Plaid and keys,
  leaving an `AccountDeletion` trace; then "Your sign-up wasn't approved"). Mail failures are
  logged by template name and never undo a decision. Each confirmed sign-up costs one email
  per superuser against Brevo's free 300 a day. The daily cron's `purge_stale_pending` deletes
  accounts still pending 14 days after `date_joined` (see Daily cron). Tests:
  `apps/users/tests/test_signup_review.py`. The sign-in backend
  (`apps/users/backends.py`, `ApprovalAuthenticationBackend`, allauth's with two overrides)
  accepts a pending account's right password, so it never counts as an axes failure (its wrong
  passwords still do), while `get_user` loads only active accounts into a session; approving
  clears the address's lockout records (`axes.utils.reset`). Login is email +
  password, then TOTP or a recovery code when 2FA is on, for non-staff only: the adapter's
  `get_login_stages` swaps allauth's `AuthenticateStage` for `StaffSkipAuthenticateStage`, which
  skips staff (a superuser who isn't staff is asked). They are asked when they open the admin
  instead (below), and before the account-security pages: `users/mfa.py`'s `StepUpMiddleware`
  sends anyone with 2FA on to `mfa_reauthenticate?next=` before `STEP_UP_URL_NAMES` (recovery
  codes view/generate/download, TOTP activate/deactivate, email, password change and set) unless
  they entered a code this session, because allauth's own reauthentication there accepts a
  password re-entry. Axes (`AxesStandaloneBackend` first in
  `AUTHENTICATION_BACKENDS`) locks an email + IP pair after 5 failures for 15 minutes; it takes the
  username from allauth's `email` credential and the IP from allauth's resolver, so both honour
  `ALLAUTH_TRUSTED_CLIENT_IP_HEADER` (`X-Real-IP` in production). allauth's failed-login limit is
  per IP only. `authenticate()` needs the request (axes). The sign-in page is
  `users/login.py`'s wrapper around allauth's (routed before `allauth.urls`, same name): a second
  Sign in press for the same email from the same address within `SIGNIN_REPEAT_WINDOW_SECONDS`
  (3; 0 in test settings) is refused with a message before the password is checked, so it
  never counts (a cache key HMACed with SECRET_KEY, no address stored), `layout.js` disables
  the button for 3 seconds on submit, and after a failed attempt `templates/account/login.html`
  warns at 2 and 1 tries left. The lockout page (`users/locked_out.html`) says what happened,
  for how long, and that approval lifts it. Sessions expire after 30 idle minutes
  (`SESSION_COOKIE_AGE` + `SESSION_SAVE_EVERY_REQUEST`), with no "remember me". The admin registers
  User (with approval shown and filterable) and Invite only (`apps/users/admin.py` unregisters everything else) and its login goes
  through allauth (`secure_admin_login`), so lockouts apply. Every other admin URL goes through
  `admin.site.admin_view`, which `apps/users/admin.py` wraps with `mfa_gate` (after Django's staff
  check, logout exempt): no authenticator redirects to `mfa_index` with "Set up two-factor
  authentication to use the admin"; no `mfa` record in the session's allauth authentication
  records (`get_authentication_records`) whose `id` is one of the user's own authenticators
  (`mfa.entered_mfa_code`) redirects to `mfa_reauthenticate?next=<the page>`. A code
  there lasts the session (30 idle minutes; sign-out clears the records); a password
  reauthentication doesn't count. Tests pin allauth 65.20.1's stage path and session records
  (`apps/users/tests/test_admin_mfa.py`). Superusers add invites in the
  admin (Invites, Add invite): `InviteAdmin.add_view` calls `services.create_invite` and shows the
  link once on a no-cache page (the list can't show it again, only a hash is stored); `create_invite`
  is the shell equivalent. Account emails (confirmation, reset, security notices) are branded: HTML
  layouts with inline styles and a dark-mode media query in `templates/account/email/` and
  `templates/mfa/email/`, a plain-text part, and `app_name`/`app_url` from the adapter's `send_mail`
  (`APP_NAME` in settings, `APP_BASE_URL`), so no email says the host name. The app is named Copia everywhere a user sees a name: the sidebar brand, every page title
  (`<page> · Copia`), emails, Plaid Link (`plaid_sync.client.CLIENT_NAME`) and authenticator apps
  (`MFA_TOTP_ISSUER`; entries added before 2026-12-04 keep the old "Budget" label and still work). Tests:
  `apps/users/tests/test_auth.py`, `test_invites.py`.
- **Transactions list and search:** `transactions/search.py` `parse(text, today)` reads the box by
  fixed rules into a `Search`: `parts` (quoted merchant, days, amounts by size, kinds,
  uncategorized; each a chip `TransactionFilterForm.active()` can take away) and `words`, each
  required in the merchant's, category's, parent's or account's name (account names are
  encrypted, so matched in Python over the user's accounts). `exactly(name)` quotes a merchant for
  a link. The list groups rows by day (`{% regroup %}`, `ui.day_heading`) in a `.ledger days` table.
- **Categorization:** `apps/transactions/services.py`. A category the user picks (on a manual
  transaction, an edit or the list's htmx dropdown) has source `user`, is never overwritten by rules
  and teaches the `MerchantRule` for that merchant_key (uncategorizing forgets it). A new row with
  no category takes the rule's category (source `learned`) unless that category is archived.
  "Apply to others" moves the merchant's other rows except `user`-sourced ones. Kind always follows
  the category, and leaving a transfer category unlinks both halves. Marking a transfer uses the
  user's first transfer category (recreated if deleted) and optionally links an unpaired row with
  the opposite amount, same currency, another account, within 5 days. Imported and synced rows can
  only change merchant, category and notes, and are removed by undoing their import. Deleting a
  category moves its transactions and rules to a chosen category (or uncategorized/forgotten) and
  makes its subcategories top-level, and deletes its budget. A category's kind locks once it has
  transactions or a budget.
- **Budgets:** `budgets.summary.overview(user, span)` lists every budget active during the span
  (`Span.containing(period, date)`), sorted in category tree order. Spending is net: rows of
  kind expense in the span (money out minus refunds), USD rows converted at their date's rate
  (see Money), and a parent's budget counts its subcategories. A USD row with no rate is left
  out and counted (`unconverted`), and the page says so. A budget for
  another period length is converted through its daily rate times the span's days (a month is
  12/365 of a year, so $300 a month is $69.04 a week and $5 a day is $155 in October) and shown
  with "≈". Totals count a subcategory's budget only when its parent has none, and each
  transaction once; spending in no budgeted category is shown separately. A row in the budget's own
  period counts what was carried in (`rollover.carried_into`, `BudgetRow.available`); a converted one
  doesn't. Progress bars are
  `<meter>` (amber from 80%, red once used up), so no inline styles.
- **Rollover and safe to spend** (`apps/budgets/rollover.py`): a budget with rollover on settles
  each closed period of its current run (from `rollover_since`, or its start date if later, to
  yesterday, not past its end date). `settlements(budget)` returns every settled period as the
  data says now: stored entries are kept up to the first one that is missing, holds unconverted
  USD rows, or ends on or after `resettle_from`; from there it reads spending once (net expense
  rows in the category and its subcategories, USD at the date's rate, bucketed by period) and
  walks the carry in memory. `settle(actor, user)` (the `settle_rollovers` cron job, as
  `Actor.system()`) saves the settlements that differ through `services.save_rollover_entry`
  (audited), deletes current-run entries that no longer hold a closed period, and clears the
  mark it read only if it hasn't moved. `signals.py`: pre_save/post_save/post_delete on
  Transaction call `mark_changed(user, earliest date)` when the date, amount, currency, kind or
  category changed (one UPDATE, only budgets with an entry ending on or after the date); a
  Category moving to another parent marks from the beginning. `services.update_budget` sets
  `rollover_since` to the current period's start when the mode or period changes (a new run),
  and a new period length deletes old entries that overlap it. `today_for(user)`: per budget
  active today, its own current period, carry in (carry_forward, from the previous period of the
  same run), spent, days left (today included) and `per_day` = max(amount + carry, 0) − spent,
  never below 0, ÷ days left, rounded down; the headline `total_per_day` counts a subcategory's
  budget only when its parent has none; plus the set-aside tally (last settled period and total
  per to_savings budget). The budgets page and the dashboard include it
  (`templates/budgets/partials/safe_to_spend.html`; the dashboard shows the headline only).
  Tests: `apps/budgets/tests/test_rollover.py`.
- **Sinking funds** (`apps/budgets/funds.py`): `Book(user, today)` loads a user's funds, their
  adjustments and the linked accounts' balance history once, then a `FundStatus` per fund.
  Saved: a linked account's balance in CAD on the day (newest snapshot on or before it, USD at
  that day's rate, never below 0); active funds sharing an account split it by target date
  (soonest first, up to each target, the rest to the last), so a dollar counts once; with no
  account, `manual_saved` walks the starting amount (dated the start date) and adjustments,
  taking a repeating fund's target as each new cycle begins (surplus carries, shortfall
  doesn't). `cycle_on(fund, day)` gives the cycle's start and target date. Per month = (target
  − saved when the month began, or at the fund's or cycle's start if later) ÷ months left
  including this one, rounded up to the cent; per week the same with Monday weeks. The month a fund starts
  in, when that's after the 1st and it isn't the only one, asks for its days left ÷ its days
  (`FundStatus.first_month`), and `per_month` is what each later month asks for;
  `this_month` = per month − what was added since, between 0 and what's left. Status: reached,
  due (from the target date), not_started, on_track (saved ≥ the even path from the cycle start)
  or behind. A one-off fund past its date (`overdue`) stops counting. `month_amount(span)` feeds
  `planning.plan.Planner` (a `FundLine` per fund in `MonthPlan.funds`, `total_funds` off
  `left_over`; this month's per-month amount, later months what's left spread evenly, later
  cycles target ÷ step months; nothing before this month). `rollover.today_for` takes
  `Book.per_day` (still needed this month ÷ days left in it, rounded up) off the headline,
  never below 0 (`Today.budgets_per_day` is the figure before). Runway ignores funds.
  Goals (kind goal) go through the same `Book`: they share a linked account's split with the
  funds, `Book.per_day` covers both, and the plan puts their `FundLine`s in `MonthPlan.goals`
  (`total_goals`, also off `left_over`; a "Goals" line and cash-flow column). `Book(user,
  today, changes)` and `Planner(user, changes)` take unsaved or edited `SinkingFund`s (the AI's
  goal proposals). `active_of(kind)`, `month_total(span, kind)` and `this_month_of(kind)`
  split by kind for each page. The AI names a goal by its `ai.refs` ref (AI proposals). The
  fund views take `kind` (`KindMixin`: a
  row of the other kind is a 404, GoalForm has no Repeats). Tests:
  `apps/budgets/tests/test_funds.py`, `test_goals.py`.
- **One-off spending** (`apps/transactions/oneoffs.py`, computed when read):
  `OneOffs.for_user(user, first, last, trips=None)` loads the user's expense rows with money out
  from 12 months before `first` to `last` (USD in CAD at the date's rate), the user's
  `planning.Trip`s overlapping the span (or the `trips` given: a trip proposal's preview with an
  unsaved or re-dated trip), and the recurring keys (every `RecurringExpense`'s `expense_keys`, plus
  merchants with a `recurring.regular_run` among those rows unless dismissed). A row in the span
  is one-off when `one_off` is yes (reason "Marked by you"), or, on auto, when its merchant isn't
  recurring and either a trip's dates hold it (any amount, reason "In trip: Montreal", badge
  "trip"; a day two trips share goes to the one that started first; this wins over the large
  rule) or it's at least `MIN_AMOUNT` $250 CAD and `MULTIPLE` 3x the median of the other purchases in its
  top-level category dated in the 12 months up to its date (every expense when fewer than
  `MIN_PURCHASES` 5, or when uncategorized; no median at all means not one-off; reason "4.0x
  your usual Travel purchase"). `no` always wins (listed in `kept_in`). `reason(row)`,
  `items(first, last)`, `excluded_ids`, `totals` (CAD amount, count, `trips` holding any of the
  items, earliest first, and `others`, the count in no trip), `trip_totals(trip)` (items whose
  date the trip holds, user-marked ones included), `trips` and `by_month` answer for any span
  inside; each `Item` carries its `trip`. Pages: the list's "One-off · large purchase" / "· trip" badge (`mark_one_offs` sets
  `one_off_reason` on a page of rows), the detail's One-off line, `transaction_one_off`
  (`transactions/<id>/one-off/`, GET form, POST also from Mark / Unmark with `next`;
  `services.set_one_off`, audited) and `one_off_list` (`transactions/one-offs/`: the last 12
  months by month with totals, a Trips card with each trip in those months and what it leaves
  out (or an Add a trip prompt), Unmark sets no, "Kept in by you" with Mark one-off and Back to
  automatic). **Forecasts:** `LeftOut` (`OneOffs.left_out(first, last, include)` or
  `oneoffs.left_out(user, ...)`) holds a span's items; `excluded` is the ids to skip (none when
  included), `amount`, and `parts`/`description` for the notice ("Montreal trip, 1 large
  purchase, 1 marked by you"; a name ending in "trip" isn't doubled; over 3 trips "4 trips");
  `unnamed` says the same without trip names ("1 trip, 1 large purchase") for the AI and stored
  check-ins and summaries.
  `wants_included(request.GET)` reads `?one_offs=include`, `switch_url(request)` flips it keeping
  the other parameters. The runway, terms, scenarios, the projection's pace, the check-in's
  12-week and the summary's 3-month averages, tighten's usual week and the AI's averages leave
  one-offs out by default (this week's or month's own spending stays actual). Check-ins and
  summaries store `average_leaves_out_one_offs` (`{amount, made_up_of}`, unnamed) and the
  check-in's projection `pace_leaves_out_one_offs`, said in the template's text ("Your average
  week leaves out $X of one-off spending (1 trip)."); the projection card adds "The pace leaves
  out $X of one-off spending." and the figure. `trends.Row.pk` lets the summary skip one-offs in
  its history months only; `tighten.week(user, today, include_one_offs)` notes only the one-offs
  in categories that get a cap (`Tightening.one_offs`). The AI: see AI chat. `templates/transactions/partials/one_off_notice.html` (`one_offs`, `url`,
  `what`) shows "Leaving out $X of one-off spending (...) from <what>. Include it." or
  "Including ... Leave it out." on Runway, Terms, a term, Scenarios (a hidden field keeps the
  switch in the form) and the projection summary (Trends, dashboard); nothing when there are
  none. Tests: `apps/transactions/tests/test_oneoff_forecasts.py`, `test_oneoff_averages.py`
  (the shared `history` fixture is in that folder's conftest). Tests:
  `apps/transactions/tests/test_oneoffs.py`, `apps/planning/tests/test_trips.py`.
- **Recurring detection and the subscription audit** (`apps/planning/recurring.py`, computed
  per page view; only dismissals are stored): `audit(user, today)` reads 13 months
  (`LOOKBACK_MONTHS`, `months_before`) of the user's expense rows with money out (never
  transfers, income or refunds), USD in CAD at the date's rate (no rate: left out, counted in
  `unconverted`), grouped by `merchant_key` across accounts. `regular_run` walks back from the
  newest charge while each gap fits one cadence (`CADENCES`: weekly 5-9 days, every 2 weeks
  11-17, monthly 28-33, every 3 months 85-97, yearly 355-375); the run needs 3 charges (2
  yearly) and every charge within 10% or $2 (the wider) of its median, else the merchant isn't
  recurring. A candidate is dropped when its last charge is over 1.5 intervals old
  (`interval_days`: 7, 14, 365/24, 365/12, 365/4, 365), when a recurring expense that hasn't
  ended covers it (`expense_keys`: its merchant's or label's key) or when it's dismissed.
  `Candidate`: amount = the latest charge in CAD, frequency, next expected (one step on from
  the last charge), the charges' most common category (a tie goes to the latest), pre-flagged
  as a subscription when that category is Subscriptions (by name) or its subcategory, and a
  `price_change` when the latest charge differs from the one before in their own currency.
  `Item` per recurring expense active today (one-offs aside): its matching charges (by
  merchant key, else label key), last charge, next payment (the plan's schedule), price change,
  monthly and yearly equivalents (`monthly_equivalent`: amount x payments a year / 12, display
  only) and `quiet` ("No charge lately": a subscription with no charge in 1.5 intervals since
  the later of its last charge and its start date). `Audit` gives the subscriptions' count,
  `monthly_total` and `yearly_total`, `others`, the candidates (most per month first) and
  `detected_subscriptions` ("N more detected, not yet confirmed": pre-flagged candidates).
  Page `planning.views.Recurring` (`/planning/recurring/`, the Bills tab under Plan): the
  headline (`planning/partials/subscription_headline.html`, also the dashboard's Subscriptions
  card when there's something to show), subscriptions and other recurring expenses with their
  audit columns, candidates with a Subscription tick, Confirm and Dismiss, and the dismissed
  list with "Offer again". `RecurringConfirm`/`RecurringDismiss` are POST only and take just a
  merchant key, finding the candidate again in the user's own charges; `services.
  confirm_detected` makes a `RecurringExpense` (source detected, the latest charge in CAD,
  from its date with no end, the most common category, label and merchant = the cleaned
  name), `dismiss_detected` a `RecurringDismissal`, and `RecurringRestore`
  (`/planning/recurring/dismissed/<pk>/restore/`, GET confirm) deletes it. Tests:
  `apps/planning/tests/test_recurring.py`.
- **Contribution room** (`apps/planning/contributions.py`, computed per page view; only
  `ContributionRoom` and the FHSA settings are stored): `movements(user)` reads the TFSA, FHSA
  and RRSP accounts' transactions with a `registered_flow` and Plaid's `InvestmentTransaction`s
  (`is_contribution`; cash rows of subtype withdrawal with money out); an account with Plaid
  investment activity counts its transactions only before its first such row, so nothing
  counts twice. `Book(user, today)` pools each type's accounts (archived ones too), converts
  USD at the date's rate (no rate: left out, counted in `unconverted`), and walks the years
  from the earliest entry, movement or FHSA opening year to this one: `room_year` is the
  calendar year, except an RRSP contribution in the first 60 days counts toward the year
  before (`period(kind, year)`: day 61 to day 60 of the next). Per `YearRoom`: the entered
  figure (basis entered), else TFSA last year's left + last year's withdrawals + this year's
  limit (`contribution_limits.tfsa_limit`; a year past the table takes the latest,
  `limit_assumed`); FHSA from `fhsa_opened_year`: 8,000 + min(8,000, last year's left) (the
  first year 8,000), capped at 40,000 less contributions before it, with
  `fhsa_contributed_before` counted in the year before the first tracked FHSA year (or the
  opening year); RRSP last year's left as a minimum (basis minimum); else unknown. `warning_for`:
  TFSA/FHSA any excess (over), RRSP over $2,000 past the limit (over) or up to $2,000 (notice),
  a passed RRSP minimum (notice), under $500 left (near). `KindRoom.needs` says what to ask for
  (room or the FHSA opening year), `Book.warnings` this year's warnings for the types shown (a
  type with accounts, entries, movements or FHSA settings). Page `planning.views.
  ContributionRoomPage` (`/planning/contributions/`, in Plan's More menu): a card per type
  with the warning (`planning/partials/room_warning.html`, also the dashboard's card, shown
  only with a warning, and the registered account page's note), room, contributed, left and
  every year. The registered account page's room card also says where that account's
  contributions come from (`activity_since`, its first Plaid investment row: Plaid's activity
  from then, else its own transactions, with a link to them); the investment activity card's
  "Contributions Plaid reported" line shows only when Plaid reports activity; `RoomCreate` (`?kind=&year=`), `RoomUpdate`, `RoomDelete`; FHSA details at
  `/settings/fhsa/` (`users.views.FhsaSettings`). A transaction's flow: its page shows it and
  `/transactions/<pk>/room/` (`TransactionRegisteredFlow`, registered accounts only, else 404)
  sets it through `transactions.services.set_registered_flow` (or `AUTO_FLOW` back to the
  rule); `banking.services.update_account` runs `refresh_registered_flows` when a type changes.
  Limits in `contribution_limits.py` (TFSA 2009-2026). Tests:
  `apps/planning/tests/test_contributions.py`, `apps/transactions/tests/test_registered_flow.py`,
  `apps/plaid_sync/tests/test_registered_flows.py` (a synced CIBC TFSA with no investment
  activity: deposits and transfers in count, interest, dividends and TFSA-to-TFSA moves don't).
- **Charts:** `apps/insights/charts.py` computes everything in Python and Decimal, counting
  spending as budgets do (net expense rows in CAD, USD converted, rows with no rate counted in
  `unconverted` for a note) and
  rolling subcategories into their parent (uncategorized rows are their own group, key `none`).
  `category_breakdown(user, span)` gives one month's slices (largest first, share to one decimal
  place, a link to the transactions; a group whose refunds outweigh its spending is left out).
  `spending_over_time` and `income_vs_expenses` cover the 12 months ending with the span
  (`income_vs_expenses(..., exclude=)` skips the given transaction ids: only forecasts pass it);
  over time draws the top 8 groups and puts the rest in "Everything else". Home shows the category chart and the
  Trends page the other two, each with a table under it, and
  `static/js/charts.js` fetches the same numbers from `CategoryBreakdownView`,
  `SpendingOverTimeView` and `IncomeExpensesView` (GET `?month=`, 400 for a bad month). Their
  serializers send amounts as strings. DRF settings in `base.py`: session auth, `IsAuthenticated`,
  JSON renderer and parser only (no browsable API). Charts use the category's palette name, which
  charts.js maps to one of four shades so repeated colours stay distinct (the lighter shade leads
  in the dark theme). Text, grid, income, expense and net colours come from app.css's `--chart-*`
  tokens, read when a chart draws, and charts redraw when the device's theme changes. The chart objects live
  outside Alpine's reactive state (Chart.js breaks inside its proxies).
- **Home:** `insights.views.Dashboard` (URL name `home`, `templates/insights/dashboard.html`),
  top to bottom: `today.brief`'s one sentence on how you're doing and, with AI on, a box that
  asks the assistant (`insights/today.py`, all Python); the getting-started checklist until done
  or hidden; four key numbers, always
  today's and each linking to its page (`rollover.today_for` safe to spend, `budgets.summary.
  overview` for this month's spending against budgets, `trends.projection` with one-offs left
  out and named, `networth.summary`), a dash and a hint when there's nothing to show; "Needs
  you" from `insights/home.py` `needs(user, today, audit=, warnings=)`, a list of `Need(key,
  text, url, action, style)` in this order: reconnects (`cards.reconnect_cards`), accounts whose
  statements are behind (`imports.coverage.behind`), import
  reviews with parsed batches, pending proposals not yet stale and pending suggestions (both
  only with AI on), the latest unread check-in, contribution room warnings, detected
  subscriptions; the section is absent when the list is empty. Then coming up (`today.coming_up`:
  dated pay and bills; a bill already charged within 4 days before, for about its amount, is left
  out) and the top 3 insight cards (`home.top_cards` skips reconnect and room
  cards, which "Needs you" already lists) beside the latest transactions, and the
  spending-by-category donut with the month pager (`?month=YYYY-MM`), its table the legend
  (`[data-swatch]`, coloured by charts.js). base.html leaves its reconnect and "not updating"
  notices off Home. Tests: `apps/insights/tests/test_home.py`, `test_today.py`.
- **Trends:** `apps/insights/trends.py` counts as the charts do (net expense rows in CAD,
  subcategories rolled up, rows with no rate counted) from its own `expense_rows`, which also
  carries the merchant (`exclude=` skips ids; only forecasts pass it). `month_over_month` (top 8 groups this month vs last, the rest as
  "Everything else"), `week_over_week` (12 Monday weeks ending with the month's last week, or this
  week; the average leaves out a week still going), `savings_rate` ((income - spending) / income
  per month from `income_vs_expenses`, None with no income), `top_merchants` (top 10 by net
  spending, purchases counted, linked to the transactions with `?q=`), `heatmap` (Monday-first
  weeks; a spending day's shade 1-4 is its rank among the month's spending days, so rent doesn't
  wash out the rest; a day with only refunds is a no-spend day), `streaks` (no-spend days, dining
  days, the longest run without dining in the month and days since dining, up to today; dining is
  the category named "Dining", any case, and its subcategories) and `projection` (this month:
  spent so far + recurring expenses still due from today, a payment counting as paid if its
  merchant or label was charged in the 7 days before its date + the everyday pace for the days
  after today; the pace is the 3 full months before this month, from the first transaction on,
  with charges matching any recurring expense and one-offs left out (`include_one_offs`, from
  `?one_offs=include` on Trends, the dashboard and `ProjectionView`), per day; `Projection.one_offs`; set against
  `Planner.month().total_spending`, except that nothing says "over plan" while budgets and planned bills
  cover less than half of the spending (`Projection.mostly_unplanned`). A past month is its actual
  spending, a future one nothing).
  The Trends page (`insights.views.Trends`, URL name `trends`, a tab under Spending,
  `?month=`) renders a table per chart and the calendar as an HTML table (no Chart.js plugin);
  `MonthOverMonthView`, `WeekOverWeekView`, `SavingsRateView`, `TopMerchantsView` and
  `ProjectionView` (`chart_month_over_month`, `chart_week_over_week`, `chart_savings_rate`,
  `chart_top_merchants`, `chart_projection`) feed the `monthOverMonth`, `weekOverWeek`,
  `savingsRate`, `topMerchants` and `projection` components in charts.js. The dashboard shows the
  projection's summary (`insights/partials/projection_summary.html`) for this month when there is
  any spending, pace or bill. The calendar's shades are app.css's `--heat-1..4` tokens.
- **Insight cards and check-ins:** `apps/insights/cards.py` computes every card on each page
  load (`every_card(user, today)`, highest severity first: alert, warning, note, good news) from
  the numbers other pages use; thresholds are module constants: (a) `budget_cards`: a weekly or
  monthly budget over (alert) or on pace to go over (spent × days ÷ days so far past the budget,
  with at least half spent; warning); (b) `category_cards`: a top-level category this month up
  ≥25% and ≥$50 on all of last month; (c) `projection_cards`: `trends.projection` over the plan;
  (d) `recurring_cards`: a detected candidate that became regular (its 3rd charge, 2nd yearly)
  in the last 31 days, and a confirmed item's or candidate's price increase charged in the last
  31 days; (e) `fund_cards`: an active goal or fund that counts and is behind; (f) `room_cards`:
  contribution room warnings of level over (alert) or notice; (g) `good_news_cards`: 3+ no-spend
  days in a row up to yesterday (since the first transaction), or last month's savings rate up
  ≥1 point on the month before; (h) `reconnect_cards`: Plaid items needing reconnect. A `Card`
  has kind, key (period key), severity, title, text, url and `figures` (category names and
  amounts as text only: what a check-in's AI may see). `insights_for(user, today, **known)`
  splits shown from dismissed (`InsightCard` rows); the dashboard passes the audit, room
  warnings and projection it already has. `DismissCard` (POST `/insights/cards/dismiss/`,
  `insight_dismiss`) finds the kind and key among the user's own cards again (else 404),
  answers htmx with nothing (the card is swapped out) and plain forms with a redirect to a
  safe `next`. The dashboard shows the top 3 with "See all N"; the Insights page
  (`InsightsPage`, `/insights/`, Overview) lists all of them, the dismissed ones folded, and the
  check-ins newest first. `apps/insights/checkins.py`: `today_local()` (America/Toronto),
  `week_ended(today)` (the Monday-to-Sunday week before), `due_week` (none once
  `last_checkin_date` reaches its Sunday), `numbers(user, week, today)` (spent, the average week
  over the 12 weeks before that the data covers, change, the top 3 categories against their
  average, `budgets.summary.overview` for the week, no-spend days, what went into goals and funds
  that week (`Book.saved_at_start` at both ends), this month's projection, today's cards),
  `template_text`, `ai_text` (AI on only: `gateway.call(task="summaries", max_tokens=1500,
  reasoning="low", max_wait=0)` with `prompt_data.checkin`; any `GatewayError`, an empty or
  over-4,000-character answer, a scanner hit in it or any `chat.unverified_numbers` keeps the
  template) and `generate(user, today, budget)` (no transactions that week, or a check-in already
  there: only marks the week handled; else writes the `CheckIn` and the date together, as the
  system, audited; the AI is skipped with under 15s left). A budget an earlier overspend used up
  (`BudgetRow.used_up_before`) is in neither count and has a line of its own. Both texts render through
  `chat_text`. Pages: `CheckInDetail` (`/insights/check-ins/<pk>/`, marks it read), `CheckInRead`
  (`.../read/`: GET confirm, POST marks read) and `CheckInDelete`
  (`.../delete/`); Home lists the latest unread one under "Needs you". Tests: `apps/insights/tests/test_cards.py`,
  `test_checkins.py`, `test_card_views.py`, `test_checkin_views.py`.
- **Monthly summaries:** `apps/insights/summaries.py`, stored as `CheckIn` kind monthly and
  read through the same pages (the templates branch on `checkin.is_monthly`; the numbers are
  `insights/partials/summary_numbers.html`, the weekly ones `checkin_numbers.html`).
  `due_months(user, today)`: the 12 months ending last month, from the first month the
  transactions cover, after `last_summary_date` (none without transactions, so a new user's first import
  is backfilled). `numbers(user, month, today)`: spent against last month and the average of
  up to 3 covered months before (see Covered periods), income, saved and savings rate,
  against last month (`trends.savings_rate`), net worth at both month ends
  (`networth.over_time`), the 3 categories that rose and fell most (a rise is `notable` past the
  insight card's 25%/$50 rule), `budgets.summary.overview` for the month, no-spend days from the
  first transaction on, goals and funds as at the month's end (`Book(user, month.end)`: saved
  in the month, targets reached, behind with names), recurring charges that became regular or
  rose in price in the month (`recurring.audit(user, month.end)`, names kept), room
  warnings (`contributions.Book(user, month.end)`) and, for the latest month only, next
  month's bills still due and planned spending (`trends.projection`). `template_text` writes
  an opening line and **What changed**, **What went well**, **What to watch** lists;
  `ai_text` sends `prompt_data.monthly_summary` (names dropped) through
  `checkins.write_prose` (shared with the check-ins: AI on, `summaries` task, `max_wait=0`,
  scanner, 4,000 characters, `unverified_numbers`). `generate(user, today, budget)` goes
  oldest first, each month in its own transaction with the date, stops with under 5s left, and
  after one AI fallback writes the rest of the run's months from the template.
  `checkins.latest_unread` puts an unread summary before an unread check-in on the dashboard;
  the Insights page lists "Monthly summaries" above "Weekly check-ins". Tests:
  `apps/insights/tests/test_summaries.py`, `test_checkin_views.py`.
- **Net worth:** `banking.networth` counts active accounts with `include_in_net_worth` (archived
  ones count nowhere, past months included) at their newest balance on or before the day valued,
  debt subtracted. USD balances convert at the rate for the day valued, not the balance's date;
  with no rate they're left out and counted. `summary(user, day)` gives the total, assets, debt,
  each group and each account; `over_time(user, spans, today)` values each month's last day
  (today for the current month, later months dropped; null before any balance) with each group's
  total (debt negative) for a stacked bar plus a net worth line; `allocation(user, day)` splits
  included investment accounts by security type from each account's newest holdings snapshot
  (CAD at its date; a cash equivalent counts as Cash), and an investment account with no
  holdings is one "Balance only" slice at its balance. The page (`insights.views.NetWorth`, URL
  name `net_worth`, a tab under Accounts) shows today; `NetWorthView` and `AllocationView`
  (`chart_net_worth`, `chart_allocation`) take `?month=` like the other charts and feed the
  `netWorthOverTime` and `allocationDonut` components in charts.js.
- **Account numbers:** free-text fields users type into (account name, institution, notes, merchant names, category names) carry
  `core.validators.no_account_numbers` (rejects 5+ digits in a row or a card number in groups of
  four); last 4 digits get their own encrypted field.
- **User scoping:** every user-owned model extends `core.models.OwnedModel`; querysets start from
  `Model.objects.for_user(request.user)` (anonymous or None gives an empty queryset). Class-based
  HTML views put `core.views.OwnedObjectMixin` first, so another user's object is a 404 (example:
  `tests/testapp/views.py`). Forms extend `core.forms.OwnedModelForm(user=...)`, which limits every
  choice of an OwnedModel to the user's own rows (the mixin passes `user`). DRF views get an
  `OwnedViewSetMixin` with the first DRF viewset over a model; the chart `APIView`s
compute from `request.user` only and take no object ID. `tests/test_cross_user_access.py` walks
  every URL pattern: each needs a `CASES` entry (A opens it with 200; B's GET is 404/403, B's POST
  404/403/405; A's object unchanged) or an `EXEMPT_ROUTES`/`EXEMPT_INCLUDES` reason, so a new
  endpoint can't skip it. Unnamed routes fail too.
- **Services and audit:** all writes go through `apps/<app>/services.py` functions that take an
  `actor` (`core.audit.Actor.for_user(user)` or `Actor.system()`; `Actor.ai(user,
  proposal)` only in `ai.proposals.confirm`, and its AuditEvents carry `proposal`) and wrap `core.services.create/update/delete`. Those validate (`full_clean`), save
  and record an `AuditEvent` in one transaction; a user actor writing another user's row raises
  `PermissionDenied`, and the owner can never change. `update` takes its "before" values and owner
  from the stored row (locked), because a bound ModelForm has already changed the instance, and
  records nothing when nothing changed. `delete` takes an optional `action` and `changes` (a Plaid
  item is "revoke"d, or deleted with Plaid's error code). `create_many` and `delete_many` do the same
  for an import's rows in a few queries, one event per row, but without `save()` or its signals: a
  caller that adds transactions sends `transactions.signals.transactions_added` so budgets re-settle.
  `OwnedModelForm` merges an edit by field over a newer one from another tab, and asks when both changed
  the same field. Views pass `form.model_data()` to the
  service and never call
  `form.save()` (example: `NoteUpdate` in `tests/testapp/views.py`). Views, the AI apply step and
  the cron never save models directly. Fields a model lists in `UNAUDITED_FIELDS` (only
  `PlaidItem`: cursors and check times) are saved without an event of their own.
- **Data export and delete** (`/settings/data/`, linked from Settings): `users/export.py` builds
  the export generically, so a new model is covered the day it exists: every `OwnedModel` gets
  one CSV (`<app>/<verbose name plural>.csv`) of its stored fields, encrypted fields decrypted,
  with a `<fk>_name` column beside links to the user's named rows, plus `account/profile.csv`
  (email, joined, 2FA on or off) and a README. Left out: `SECRET_FIELDS` (Plaid client ID,
  secret and access tokens, AI keys and account IDs), blind indexes, the password hash and 2FA
  secrets. A new field whose name ends like a credential fails a test until it's listed. Text
  cells starting with `= + - @` get a leading `'` (spreadsheet formulas); numbers don't.
  `export.stream(user)` yields the zip in pieces through an unseekable pipe (never on disk,
  never whole in memory), reading rows a page at a time by (created_at, pk), with no
  server-side cursor. A failure partway is logged through `SafeFormatter` and the zip stops
  without its index, so the download is plainly broken rather than quietly short. `DataExport`
  (POST `/settings/data/export/`) records an "export" AuditEvent on the user and returns a
  `StreamingHttpResponse`. `users/deletion.py`
  `delete_account(actor)`: revokes every Plaid item first (`plaid_sync.services.revoke_items`:
  Plaid unreachable stops it with nothing else changed, and a retry resumes), then in one
  transaction deletes the keys, the user (every owned row cascades), axes records carrying the
  email, the admin's `LogEntry` rows about the user (they belong to the staff member, so they
  don't cascade) and the user's sessions, and writes one `AccountDeletion`. `AccountDelete`
  (`/settings/data/delete/`) asks `DeleteAccountForm` for the password, plus an authenticator
  or recovery code when 2FA is on (checked only after the password, through allauth's MFA
  form; between the two, `deletion.check_plaid_reachable` asks Plaid's read-only institution
  list with each set of keys that has items, so a code is never spent on a delete Plaid would
  stop; if Plaid drops between that check and the revoke, the page says to use a fresh code), limited to 5 tries per 15 minutes per user (`ACCOUNT_RATE_LIMITS["delete_account"]`);
  then signs out and redirects to the login page. Tests: `users/tests/test_export.py`,
  `test_deletion.py`.
- **Friend onboarding:** the privacy note is one partial
  (`templates/users/partials/privacy_note.html`: the short version, what's encrypted and what
  isn't, what the operator could technically read and use, Plaid, what the AI sees, export and
  delete) fed by `users.views.privacy_context()`, which passes the AI lists from
  `ai/data_rules.py` word for word. It shows on the invite page before signup
  (`users/invite_welcome.html`), at the public `/privacy/` (`PrivacyNote`,
  `@login_not_required`; signed out it links nowhere private), and is linked from the signup
  page (`templates/account/signup.html`), Settings, Your data, the checklist
  and the Plaid guide. A change to what's encrypted, the admin, the hosts or the delete record
  must update the note. No consent is stored. The getting-started checklist
  (`users/onboarding.py`, `checklist(user)`) is computed per view from the user's own rows:
  accounts, transactions, income, budget, plus optional two-factor and AI. The dashboard shows
  it (`users/partials/checklist.html`) until the four core steps are done or the user hides it
  (`UserSettings.checklist_dismissed`, POST `/settings/checklist/`, `ChecklistToggle`, audited);
  Settings can bring it back. The Plaid setup guide (`/plaid/guide/`, `plaid_sync.views.SetupGuide`,
  static) covers Sandbox, the Trial plan and its limits, and rotating keys; `screenshot-placeholder`
  paragraphs mark where screenshots go. Linked from Bank connections, the keys form, the
  checklist and Settings. Tests: `users/tests/test_onboarding.py`, `plaid_sync/tests/test_guide.py`.
- **Change log** (`/settings/changes/`, `core.views.AuditLog`, linked from Settings and Your
  data): a read-only, GET-only list of request.user's AuditEvents, newest first, 50 a page.
  `core/audit_log.py` words each event (`present`): actor as You, AI or Automatic; action as
  Added, Changed, Deleted or the capitalised verb; the model's verbose name (the raw
  `object_type` if the model is gone); a summary (an update's changed fields, otherwise the
  row's name-like value); and the values, with encrypted fields as "changed" only, as stored.
  An AI event links to its proposal (`ai_proposal`), or says the proposal was deleted.
  `core.forms.AuditFilterForm` filters by actor, action and object type (the choices are the
  ones in the user's own log) and by local-day date range; an invalid filter shows everything.
  The page adds no model, service or write. Tests: `core/tests/test_audit_log.py`.
- **Encryption:** `core.fields.EncryptedTextField` stores a Fernet token from `core.crypto`
  (MultiFernet keys from `FIELD_ENCRYPTION_KEY`, split on commas: the first encrypts, the rest only
  decrypt). Every lookup but `isnull` raises `FieldError`. For equality and dedupe, services store
  `crypto.blind_index(normalised_value, purpose)` (HMAC-SHA256 under `BLIND_INDEX_KEY`, with a
  per-field purpose) in a `core.fields.BlindIndexField` named `*_hash`. `BLIND_INDEX_KEY` is never
  rotated, because some hashes (e-transfer labels) have no stored plaintext to rebuild from.
  Rotation: put a new key first in `FIELD_ENCRYPTION_KEY`, deploy, run
  `manage.py rotate_encryption_keys` (re-encrypts every EncryptedTextField plus allauth MFA
  `secret`/`seed`/`migrated_codes`, in batches; `--dry-run` only checks; a value no key decrypts
  stops that model without printing it), then drop the old key. The Django admin registers only
  users and invites, never financial models.
- **Money:** `Decimal` everywhere, never float. Amount columns use `core.money.money_field()` (14
  digits, 2 places) beside a `currency_field()`; templates show amounts with `{% load money %}`
  `{{ amount|money }}` (2 places, thousands separators; SQLite returns subquery decimals
  unquantized, so never print a raw annotation). Debt balances are the positive amount owed and
  net worth subtracts the debt group. `core.fx` converts
  at the Bank of Canada rate (Valet's FXUSDCAD series, no key) on the date, or the nearest earlier
  one; each amount converts and rounds half up to the cent before summing. A page collects the
  dates of its non-CAD amounts and calls `fx.rates_for(days)`: `ensure_rates` first fetches only
  what the `ExchangeRate` table lacks (a rate on or before the first day, from a week earlier;
  the days after the newest stored rate), with a 5-second timeout, each gap asked for at most
  once an hour (a cache key, answered or not), never raising; then one query loads a
  `RateTable` whose `to_cad(amount, currency, day)` gives None when no rate is known, and the
  caller leaves that amount out and counts it. No non-CAD dates means no query and no fetch.
  `fx.to_cad(amount, currency, day)` does the same for one amount. Budgets are CAD, and USD
  transactions count toward them and in charts at the transaction-date rate. USD balances (account
  list and history) and holdings totals show USD plus "≈ CAD" at their date's rate
  (`banking.views.add_cad`); totals are CAD. Registered contributions convert at the
  contribution-date rate (`planning.contributions`).
- **Dates:** "Dec 24, 2026", or "Dec 24" when the year is plain: `config/formats/en_CA/formats.py` for
  templates, `core/dates.py` for Python. Canadian amounts carry no currency code.
- **Covered periods:** `transactions/coverage.py` says which months and weeks the transactions cover (a
  month from its 7th day, a week from its 3rd). Every average and comparison uses it: runway, Trends,
  check-ins, summaries, tighten and the AI's builders. The projection also needs 28 days
  (`trends.PACE_MIN_DAYS`).
- **CSP:** Django's built-in `ContentSecurityPolicyMiddleware` with `SECURE_CSP` in `base.py`, so
  dev and tests enforce it too: everything `'self'`, images also `data:` (allauth's TOTP QR code),
  `object-src`, `base-uri` and `frame-ancestors` `'none'`, no `unsafe-inline` or `unsafe-eval`.
  Only the Plaid Link and Reconnect pages allow Plaid (`plaid_sync.views.link_csp`: Link's script and a
  `frame-src` of `https://cdn.plaid.com/`, set on that response); `SECURE_CSP` never names it.
  No inline scripts or `style=` attributes
  (a test enforces it); styles come from `static/css/app.css`. Scripts may still set
  `element.style` (CSSOM, which the CSP allows): Chart.js does, and charts.js reads tokens that way.
- **Response headers:** besides the CSP, every response carries `X-Frame-Options: DENY`,
  `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin` and
  `Cross-Origin-Opener-Policy: same-origin` (Django's SecurityMiddleware), plus HSTS in
  production. `core.middleware.NoStoreMiddleware` (right after WhiteNoise, so static files keep
  their own long-lived caching) adds `Cache-Control: no-store, private, ...` to every page and
  JSON answer that doesn't set its own, so the Back button after signing out shows nothing.
  `core.middleware.PermissionsPolicyMiddleware` adds `Permissions-Policy` switching off the
  browser features the app never uses (camera, microphone, geolocation, payment, USB and the
  rest of `PERMISSIONS_POLICY`) on every answer except the Plaid Link and Reconnect pages
  (`PERMISSIONS_POLICY_EXEMPT`), where Plaid's own iframe runs. Only feature names Chromium
  recognizes: an unknown one logs a console warning on every page.
  Error pages carry all of them too. Tests: `apps/core/tests/test_hardening.py`.
- **Rate limits:** all on allauth's limiter and the cache (the shared DatabaseCache in
  production), with every rate in `ACCOUNT_RATE_LIMITS` (`base.py`). allauth applies its own
  (signup, password reset, `login_failed` per IP) and answers with `templates/429.html`; axes
  does the login lockout. Ours go through `core.ratelimit.allow(request, action, user=, key=)`,
  which also counts GETs (allauth's public `consume` doesn't; this calls the function behind it):
  `import_upload` 60 a minute and 300 an hour per user (each posted file, before it's read; the
  multi-file endpoint answers JSON `errors` with 429, the plain form the 429 page),
  `data_export` 10 an hour per user (a message on Your data; a refused export isn't audited),
  `plaid_webhook` 120 a minute per sending IP (a bare 429 before the body is read) and
  `cron_run` 6 an hour for the whole app, counted only after the secret checks out (a bare 429;
  requests without the secret stay a bare 401 that touches no cache or database), and
  `signup_review` 20 a minute and 100 an hour per IP (the 429 page, before the link is read).
  `delete_account` is in `users/forms.py`. A view adds a limit by naming a rate in the setting
  and calling `ratelimit.allow`; `ratelimit.too_many(request)` is the 429 page.
- **Error pages:** `templates/404.html`, `403.html`, `400.html`, `403_csrf.html` (Django's own
  handlers and its CSRF failure view) and `429.html` extend `base.html`: the sidebar when signed
  in, the centred card when not, and never the reason. `500.html` stands alone (no `base.html`,
  context processors, session or database, since one of them may be what failed) and is
  rendered by `core.views.server_error` (`handler500` in `config/urls.py`) with only the theme
  cookie. Locally they show only with `DJANGO_DEBUG` off. `tests/testapp/urls.py` has its own
  plain `handler404`, since its urlconf lacks the routes `base.html` links to.
- **Logs:** production logs to stderr, which Vercel keeps (`LOGGING` in `production.py`;
  Django's DEBUG-only console handler and `mail_admins` are dropped). `core.logs.SafeFormatter`
  prints an exception's class and frames (file, line, function, our source line) for the whole
  chain of causes and never its message, which can quote row values or a provider's response;
  `core.logs.RoutePath` rewrites request log lines to status, method and URL pattern
  (`500 GET invite/<str:code>/`), never the path, which can hold an invite code or a reset key.
  Root level is WARNING, with `apps` and `django` at INFO: libraries log at INFO what we don't
  want kept (the AI SDKs' HTTP client logs every request URL, and a Cloudflare URL holds the
  account ID). `axes` stays at WARNING (a failed sign-in logs the email, address,
  browser and path; a successful one logs nothing). Our own log calls carry IDs, counts and job
  names only: `ai.gateway` (user ID, task, scanner kinds of a blocked call), `core.cron` (job
  name, user ID), `core.fx` (dates), `users.deletion` (row and item counts). Vercel's own
  request log still records every path, which the app can't change. Tests:
  `apps/core/tests/test_hardening.py`, `tests/test_production_settings.py`.
- **Frontend:** full pages extend `templates/base.html` (example: `templates/banking/account_detail.html`; see Layout and styling);
  interactive parts are HTMX partials (`request.htmx` from django-htmx) and Alpine handles small
  client state. Alpine is the CSP build, so attributes hold only simple expressions and any logic
  lives in components registered with `Alpine.data(...)` in our own static JS (`static/js/`,
  loaded through base.html's `alpine_components` block, which comes before Alpine so the
  `alpine:init` listener is in place; example: `static/js/imports.js`). Pages work without JS
  where they can (the upload form falls back to one file). htmx runs with
  `allowEval: false` and no `style` in `attributesToSettle` (meta tag in `base.html`: settling
  would copy an inline style attribute, which the CSP refuses). The CSRF token rides on every htmx request through
  `hx-headers` on `<body>`. Charts fetch JSON from DRF endpoints in `apps/insights/` (see Charts).
- **Forms:** `static/js/forms.js` (loaded last) sends a form once per press, shows it's on its way,
  keeps it on the page when there's no connection, checks first when the page is over 10 minutes old,
  and puts an htmx picker back to what's saved when a change didn't get through.
  `SentTwiceMiddleware` sends an identical form from the same page (same CSRF token, so the same body)
  to where the first one went; the session keeps hashes of the last 20, and `cache.add` claims a form while
  it runs, so two copies at once save one. `tests/test_browser.py` runs these scripts in Chromium. Dates that people type go
  through `core.validators.plausible_date` or `not_in_the_future`. `core/form_errors.py` gives every form
  field plain error words; `ACCOUNT_FORMS` and `users/confirm.py` do it for allauth's pages
  (`confirm.py` imports `allauth.account.internal`, so check it when allauth is upgraded).
- **Layout and styling:** `templates/base.html` draws a left sidebar (signed in) or a top bar
  (signed out) and `<main id="main">` with a skip link. The sidebar holds five sections from
  `core.navigation.NAV`, each a `Section` of `Tab`s: Home (one page, no row); Assistant (Chat,
  Proposals, Suggestions, Activity); Spending (Transactions, Budgets, Insights, Trends); Plan
  (Monthly plan, Goals & funds, Bills, Runway; More: Scenarios, Trips, Terms (term mode),
  Contribution room); Accounts (Accounts, Net worth, Import, Bank connections; Returns under More). A section's
  link goes to its first tab. `navigation.layout_for(path, flags)`, passed in as `nav` by the
  `core.context_processors.layout` context processor, gives `sections` for the sidebar and
  `section` for the current section's tab row, which base.html draws at the top of `<main>`
  (`nav.section-tabs`: at most four tabs in the row, `more=True` tabs in a `<details
  class="tab-more">` whose summary shows the current tab's label). A new page slots in by
  adding a `Tab` (with `prefixes=` when its pages live outside its own URL, as Accounts' do
  under `/banking/` and Goals & funds' under `/budgets/funds/`). The current section and tab
  get `aria-current` ("page" on their own URL, "true" elsewhere among their pages; only one
  tab is current: where tabs overlap, as Runway's `/planning/runway/` inside Monthly plan's
  `/planning/`, the longest match wins). Settings (`templates/users/settings.html`) is the hub
  for set-up-once things: six cards of links, one per `Group` in `navigation.SETTINGS`
  (Preferences: theme switch, term mode toggle, FHSA details; Organize: Categories, Labels,
  column mappings; Assistant: AI settings, monthly limit; Security: two-factor, password; Your
  data: privacy note, export or delete, change log; Getting started: checklist, Plaid guide),
  each card's `<h2 id>` the group's `anchor`. Settings is in the account menu, not the sidebar,
  so its pages mark no section and have no tab row: `layout_for` also returns `settings` (url,
  current, group), base.html puts `aria-current` on the account menu's Settings link (and
  `is-current` on the menu) and, on a page inside a group's `prefixes`, draws
  `nav.settings-trail` ("Settings › Organize", the second link going to the group's card) where
  the tab row would be. A group's prefix competes with the tabs by length, so `/imports/mappings/`
  is Settings' and `/ai/chat/` stays the Assistant's while `/ai/` (AI settings, keys, models)
  is Settings'. A new set-up-once page slots in by adding its prefix to a `Group` and a link
  to that card. Goals and Sinking funds share a tab and each page has a `segmented`
  switch to the other. Each sidebar item has a line icon: `Section.icon` names a
  `<symbol>` in `static/vendor/icons.svg`, drawn with `<svg class="icon"><use href="{% static
  'vendor/icons.svg' %}#name">` (same origin, so the CSP allows it; see Vendored assets). Under
  900px the sidebar becomes a top strip (brand "Copia", account menu) and the five sections a fixed
  bottom bar, icon above label. The account menu is a `<details>`: email, Settings and
  sign out; it and the More menu close on Escape or a click outside (`menu` in
  `static/js/layout.js`; without JS they're plain `<details>`). Styling is
  `static/css/app.css` only, a calm, minimal look: a neutral page (`--bg`), surfaces
  (`--surface`: cards, stats, tables, filters, empty states) set apart by space with no
  outline or shadow, a faint fill inside a surface (`--surface-2`), hairlines (`--border`)
  only between rows, a visible edge (`--border-strong`, 3:1) on fields, and one accent
  (`--accent`: links, the primary button, the current tab's underline, focus, progress);
  status colours carry meaning only. Sizes come from two scales, `--space-1` to `--space-8`
  and `--text-xs` to `--text-3xl` (key numbers in `.stat dd` use `--text-2xl`). Colour tokens
  are `light-dark()` pairs, so the device picks the theme
  unless the `theme` cookie (set by POST `/theme/`, `core.views.set_theme`: system|light|dark,
  HttpOnly, a year; system deletes it) makes base.html put `data-theme` on `<html>`. Templates
  stay semantic and mostly classless (Django's `as_div` forms, tables, `<meter>`, `<details>`),
  plus a few classes: `page-header` (with `crumb` and `actions`), `button primary|danger|small|link`,
  `card`, `grid`, `stats`, `toolbar`, `pager`, `segmented`, `filters`, `form-actions`,
  `table-scroll` around every table, `num` on amount columns (`positive` for money in), `empty`
  for empty states with a call to action, `badge`, `date` on a date column (no wrapping), `icon` on a sprite `<svg>`, `details` on `<dl>`, `confirm` for confirm
  pages (danger button for deletes), `entrance` on `<main>` for sign-in-style pages (`main_class`
  block). `tests/test_design.py` fails on any `style=`, `<style>`, inline `<script>` or `on*=`
  handler in a template, and checks WCAG contrast of every token pair in both themes (4.5:1
  text, 3:1 borders, focus and chart marks), that every `var(--x)` used is defined, that the
  surface classes keep no border or shadow, and that the sprite holds exactly the icons `NAV`
  names. Example page: `templates/banking/account_detail.html`. Every page uses one header:
  `<header class="page-header">` with the page title as the only `h1`, at most one short
  muted line, and `actions` holding at most one `button primary` (secondary actions are plain
  buttons or links); a `crumb` ("← list or parent") only on pages below a tab's own page
  (detail, form and sub-pages such as plan items, net pay or one-off spending), never on a
  tab's own page; no header links that only reach a sibling tab (the tab row does that) or
  the other side of the Goals/Sinking funds switch, while links that carry context stay (a
  category's transactions, an account's transactions, "N proposals waiting"). Empty states are
  `empty` with one sentence and one call to action; confirm pages are `card confirm`, with a
  `danger` button for deletes, discards, undos and disconnects. `TestPageHeaders` in
  `apps/core/tests/test_layout.py` checks the header rules on every tab page and the crumb on
  common sub-pages. The Assistant's four tabs
  (`ai/chat.html`, `proposals.html`, `suggestions.html`, `activity.html`) are titled by the
  tab's name (Chat, Proposals, Suggestions, Activity), have no crumbs or links to each other
  (the tab row has them), and with AI off each shows `ai/partials/ai_off.html` (an `empty
  ai-off` box: what the page is, that AI is off, one "Open AI settings" button) while what
  is already saved (old chats, waiting proposals, the AI record and monthly limit) stays
  readable. The chat list (`.chat-list`) is each chat's title (two lines at most, the current
  one `aria-current`) over a quiet date and Delete line, scrolling inside its card when long.
- **Phones:** under 700px `layout.js` gives each cell of a `.table-scroll` table with 4 to 6 columns
  (or a last "Actions" column) its heading as `data-label`, the class `stacks` and ARIA table
  roles, again after each htmx swap; app.css then lays rows out as blocks. Wider tables scroll with
  their first column sticky. `.ledger` tables (transactions, imports, Home) have their own phone
  layout. `.num` never wraps. Under 900px `back.js` adds one history step while the assistant or the
  search covers the page, so Back closes it. On touch screens app.css widens what can be pressed past
  what's drawn, and `layout.js` opens a ledger row from anywhere on it. htmx keeps no page copies
  (`historyCacheSize` 0).
- **Palette:** `core/partials/palette.html` and `palette.js` on every signed-in page: Ctrl K, Cmd K,
  "/" or `[data-palette-open]`. Its rows are links from `navigation.commands()` (`ACTIONS`, each
  tab, Settings pages; a new tab appears by itself, `PAGE_WORDS` adds search words), plus "Find" (the
  transactions search) and, with AI on, "Ask".
- **Installed app:** `/manifest.webmanifest` (`core.views.manifest`, no sign-in, cached a day in the browser only) with
  shortcuts to Ask, Import and Add; icons in `static/icons/`; `viewport-fit=cover` with safe-area
  padding. No service worker (decision "Installable, with no service worker").
  `SignedOutHtmxMiddleware` turns a sign-in redirect answering an htmx request into a 204 with
  `HX-Refresh`, so the page reloads into sign-in.
- **Vendored assets:** never edit `static/vendor/` by hand. Change a pin in
  `scripts/vendor_assets.sh` and re-run it: it verifies each npm tarball's sha512, copies the file
  (plus its source map if the file references one, or production collectstatic fails) and rewrites
  `static/vendor/VERSIONS.md` with each file's SHA-256. It also builds `static/vendor/icons.svg`,
  the line-icon sprite, from the pinned `lucide-static` package (ISC): one `<symbol id="name">`
  per name in the script's `ICONS` list, shapes only. A new icon is a name added to `ICONS`
  (and to a `Section`), then a re-run. `tests/test_smoke.py` runs collectstatic
  with the production manifest storage.
- **Serverless work (no workers):** anything slow runs inside a request with a
  `core.timebudget.TimeBudget` (well under Vercel's 300s), and must be idempotent and resumable
  (Plaid cursors, batch statuses, `due` dates). Triggers: user actions, an HTMX request fired on
  page load (for example "sync if stale" after login), Plaid webhooks, and `/cron/daily/`.
- **Daily cron:** `core.views.cron_daily` at `/cron/daily/` is GET only (Vercel's cron sends GET)
  and `@login_not_required`. It checks `Authorization: Bearer <CRON_SECRET>` with
  `hmac.compare_digest` and answers a bare 401 otherwise, including every request while
  CRON_SECRET is unset (`test.py` forces it empty). A run past the `cron_run` limit (6 an hour,
  see Rate limits) gets a bare 429. It then calls `core.cron.run_daily` with a
  `TimeBudget(CRON_TIME_BUDGET_SECONDS)` (240s) and answers JSON counts only (jobs, users done,
  users left, failures). An app adds a job by decorating `job(user, budget)` with
  `@core.cron.register("name")` in its own `cron.py`, imported from its `AppConfig.ready()`
  (example: `apps/imports/cron.py`). Work that isn't per user registers `job(budget)` with
  `@core.cron.register_global("name")` (names shared with per-user jobs): global jobs run once,
  before the users, under the same transaction and logging rules, and a failure is recorded as
  `(name, None)`. `run_daily` goes through active users by primary key and runs
  each job in its own transaction, unless it was registered with `atomic=False` (a job that commits
  its own steps, like the Plaid sync's pages); a job that raises is rolled back (or keeps what it
  committed) and logged by job name and user ID only (never the exception text), and the rest go on.
  Jobs: `fx_rates` (global, `apps/core/fx.py`: from a week before the newest stored rate to
  today, two years back on the first run; Valet down counts as a failure), `purge_stale_pending`
  (global, `apps/users/cron.py`, `atomic=False`: deletes accounts still pending 14 days after
  sign-up, one transaction each, at most 50 a run (`PENDING_PURGE_PER_RUN`), stopping when the
  budget runs out; pending rows that are active, staff or own Plaid keys or items are logged
  and left, since `delete_unapproved` revokes nothing, and logs a warning when
  sign-ups are pending and no active superuser has an email; pending accounts are inactive, so
  the per-user jobs never see them), `purge_stale_imports` (`apps/imports/cron.py`) and `plaid_sync` (`apps/plaid_sync/cron.py`,
  `atomic=False`: `sync_stale` with a 12-hour threshold, since Vercel's cron drifts within its
  hour, then purges webhook events older than 90 days), `ai_suggestions` (`apps/ai/cron.py`,
  `atomic=False`, at most 60s per user) and `settle_rollovers` (`apps/budgets/cron.py`: settles
  closed periods and re-settles marked ones) and `weekly_checkin` (`apps/insights/cron.py`,
  `atomic=False`: the AI call runs outside a transaction, at most 45s per user; see Insight cards
  and check-ins) and `monthly_summary` (`apps/insights/cron.py`, `atomic=False`, at most 90s
  per user; see Monthly summaries). When the budget runs out, the remaining
  users wait for the next run, so jobs are idempotent and write through services as
  `Actor.system()`. Tests: `apps/core/tests/test_cron.py`.
- **Statement import:** one file per request (4 MB max, under Vercel's 4.5 MB body limit) with only
  `MemoryFileUploadHandler`, so uploads never touch disk (`FILE_UPLOAD_MAX_MEMORY_SIZE` is 5 MB,
  since the handler drops a bigger body rather than spooling it). Built in `apps/imports/`: a bank
  layout is a `parsers.base.CSVLayout` (header, date/amount/description columns, date format,
  sign flip, optional type column with skipped types and currency column) or, for files with no
  header (CIBC), a `DebitCreditLayout` recognised by the shape of the first line; `parsers/pasted.py`
  puts transactions copied from a bank's page back into columns; each names its
  bank and is registered in `parsers.LAYOUTS`. `services.create_batch` parses, refuses rows in
  another currency than the account, strips identifiers (`cleaning`), suggests categories from
  merchant rules and bulk-creates rows, into a new `ImportGroup` or an earlier one (at most 3,000
  pending rows per group). Several files go into one review: the upload page's Alpine component
  posts each file with its account to `/imports/new/file/` (JSON) one request at a time, and
  `/imports/new/?group=` adds one file without JS. The review at `/imports/review/<group>/` posts
  one form (include + category per row) to `confirm_group`, which runs `confirm_batch` for every
  pending file in one transaction, creating transactions through
  `transactions.services.create_imported_transaction`; discard and undo stay per file, and undo
  uses `delete_imported_transaction`. The review warns when a file's bank isn't the account's
  institution.
  Brokerage activity exports (Milestone 12) are sniffed first in `create_batch` (any file that
  isn't a PDF and isn't read with a new mapping): `parsers/activity.py` finds a layout by its
  header (the required columns present, in any order, extra columns ignored, within the first
  20 non-blank rows), reads rows into `ActivityRow`s and skips rows whose date can't be read
  (footers, a "Total" row). The bytes are sniffed: a file starting with `<` after whitespace or
  a BOM is HTML, read by `html_rows` (a standard-library `html.parser` table reader: every
  `<tr>`'s `td`/`th` cells, whitespace collapsed, entities decoded, `<br>` a space, colspan
  padded, head/script/style ignored, fed in 64 KB chunks); an HTML file no layout recognises is
  refused (no statement layout is HTML); a zip (`PK\x03\x04`) is an `.xlsx`, read by
  `xlsx_rows` (openpyxl `load_workbook(io.BytesIO(data), read_only=True, data_only=True)`, the
  active sheet, cells as text: dates ISO, floats in their shortest exact form via
  `Decimal(repr())`, so no float math; the zip's unpacked size capped at 32 MB; a damaged
  workbook, and one no layout recognises, refused); an OLE2 binary `.xls` (`D0 CF 11 E0`) is
  refused with a message; anything else is CSV (utf-8, utf-16 with a BOM, or cp1252). Built so far: `WealthsimpleActivity` (wealth-sleuth's columns and type map as
  (InvestmentType, subtype): Trade/BUY and SELL, Dividend and Interest (cash), Tax (fee/tax),
  MoneyMovement EFT/EFT_IN/E_TRFIN (cash/deposit) and TRANSFER/TRANSFER_TF (transfer), any
  negative MoneyMovement cash/withdrawal (the sign rule), a corporate action with no cash amount
  transfer/split, anything else cash/other; buys' quantity positive and sells' negative, a cash
  movement's quantity its size, commission as a positive fee, CAD when no currency) and
  `QtradeActivity` (the HTML-table `.xls`: Entry Date, Settlement Date, Action, Symbol,
  Description, Qty, Price, Comm., Net Amount; `QTRADE_TYPES` keyed by the Action, spaces
  collapsed, upper case: BUY, SELL, CASH RECEIPT cash/deposit, US/CDN CASH DIVIDEND and DIVIDEND
  cash/dividend, IRS WHT and IRS WHT(TREATY)- POOL 2 fee/tax, anything else cash/other; the
  security name is the Description on rows with a symbol; every row CAD unless the file has a
  Currency column; fingerprint brokerage `qtrade`) and `DisnatActivity` (the `.xlsx`: Trade
  Date, Settlement Date, Transaction Type, Symbol, Description, Quantity, Price, Settlement
  Amount required, Price Currency, Account Currency and Commission Paid optional;
  `DISNAT_TYPES` keyed by the Transaction Type: BUY, SELL, DIVIDEND and TRUST DIVIDEND
  cash/dividend, WITHHOLDING TAX fee/tax, CONTRIBUTION and DEPOSIT REC'D VIA CAISSE cash/deposit,
  TRANSFER IN/OUT and INTERNAL TRANSFER transfer, CANCELLATION and anything else cash/other; the
  quantity read only on buys, sells and transfers (TRANSFER IN positive, OUT negative, INTERNAL
  the file's sign), else 0 (a deposit takes its size); a "-" or blank trade date takes the
  settlement date; currency per row: Price Currency, else Account Currency, else CAD; names
  through `clean_security_name` and descriptions through `strip_disnat_accounts` (the `5MB...`
  account IDs); fingerprint brokerage `disnat`). `xlsx_rows` reads at most `MAX_XLSX_ROWS`
  (10,000, else refused) and `MAX_XLSX_COLUMNS` (64) cells wide, as openpyxl pads rows to the
  sheet's claimed `<dimension>`; in `parse`, blank lines count towards the 20-line header search. The rows go
  to `activity.stage` (rows keep their own currency, CAD or USD) in the same group as
  statement files; the 3,000-row group cap counts both kinds. The review shows an activity file
  in its own table (`partials/activity_review.html`: type and subtype, contribution or
  withdrawal badge, security, quantity, price, amount and currency); duplicates show "Already
  imported" with no checkbox. `confirm_batch` hands an activity batch to `activity.confirm`.
  Securities: `SecurityBook` matches the user's securities by `normalise_symbol` (`.TO`, `-U`,
  `-C` dropped; Plaid's preferred over hand-entered), else `manual_security` with the normalised
  ticker and `security_type(name)` (ETF/TRUST → ETF, else equity; Wealthsimple's `CASH` is an
  ETF). An existing security is reused unchanged.
  Intake (`static/js/imports.js`, `partials/intake.html`): each dropped, picked or pasted file is
  first posted to `/imports/new/check/` (`ImportCheck`), which saves nothing and answers what
  `intake.inspect` found: layout, dates, totals, closing balance, the account and why
  (`match_account`: last 4 digits, 2+ transactions already there, earlier files like it, the only
  account it fits; `sure` False or no account asks the user). Bank and currency must agree first;
  the number is compared before the account type (a PDF's type is read from its words), and a file
  waiting for review counts as its account's number. It isn't sure when several accounts fit and
  only an earlier file points at one, or when the types differ. It also gives a new account's
  details (imports.js opens one account per different number, currency or bank), and for an
  unknown layout the guessed columns (`Preview.guess`; `proves` when the running balance adds up)
  with example rows. `ImportUpload.account_for` repeats the match when a file comes with no
  account (no JS). `parsers/ofx.py` reads OFX 1 (SGML) and 2 (XML) with one tag scanner; several
  accounts in one file are refused with what to do; FITIDs aren't kept. `static/js/drop.js` and
  `core/partials/drop.html` take a file dropped on any signed-in page: a dialog loads
  `/imports/new/form/` (`ImportIntake`) and imports.js, which finds the files in
  `window.copiaDropped` (or a `copia-files` event when the form is already there).
  Closing balances (`balances.py`): `offers` gives the review one per account and file (stated, or
  `counted` from the last balance plus what moved), `confirm_group(closing=)` saves the ticked ones
  as MANUAL snapshots, `undo_batch` takes back one it added. `ReviewForm.review_files` sorts rows
  into worth a look, ready (folded past 8) and already there; after confirming, `recap.for_group`
  shows what changed. Catch-up (`coverage.py`): an account is behind after 3 days when Plaid can't
  read its bank, 35 days when it's kept by importing, counted from the last transaction or the day
  the file says it covers (never the balance's date: an old month downloaded today has today's);
  `BANK_STEPS` holds each bank's download steps.
  Import intelligence (`apps/imports/intelligence.py`, run by `create_batch` before the rows are
  bulk-created): `transactions.rules.Categorizer(user)` suggests a category per row: an exact
  learned rule (source learned, confidence 1.00), else a learned rule whose key is a whole-word
  prefix of the merchant or the reverse, 4+ characters (learned, 0.60), else the first built-in
  keyword rule (`DEFAULT_RULES`: whole-word keywords, a default category name, optional
  money-in/out direction; skipped if that category was renamed, archived or changed kind; rule,
  0.70). Below `LOW_CONFIDENCE` (0.80) the review says "Check"; keeping such a suggestion on
  confirm teaches the exact rule. `flag_duplicates` points a row at a transaction in the same
  account, or a pending row of another file into it, with the same date and amount and the same
  description_hash or merchant_key, each matched once; duplicates start unticked.
  `match_transfers` gives each row that isn't a duplicate or settled (`is_settled`: the user's
  category, or an exact learned one, that isn't a transfer) the closest unpaired opposite amount
  in the same currency and another account within 5 days, among saved transactions not already
  proposed by a pending row and the rows of other files in the same group; a tie matches
  nothing. A matched row is suggested the transfer category (source rule, no confidence).
  `confirm_group` confirms every file, then `link_transfers` runs `mark_transfer` for rows that
  kept a transfer category (skipping a saved half that was paired or settled since), and only
  then deletes the rows, since deleting one file's rows clears the others' matches; last,
  `transactions.transfers.link_sure` links what's certain among saved rows. Discarding a
  file gives rows matched with it their usual suggestion back (`release_transfer_matches`).
  Wealthsimple investment buys and sells are skipped until holdings land.
  Plaid vs imported duplicates (`transactions/dedupe.py`): `matches(left, right)` pairs rows of
  one account with the same amount, at most `DUPLICATE_DAYS` (3) apart and a similar merchant
  (`similarity`: same bank text or merchant key, else a shared distinctive word of 4+ letters
  or a difflib ratio of 0.6, both ignoring `GENERIC_WORDS`), ranked most similar then closest;
  each must be the other's best, a tie between different rows matches nothing and alike rows
  (same date, merchant and text) pair off. `flag_duplicates` runs it after the exact rule
  against the account's Plaid rows (window padded by 3 days), so the review shows "Already
  synced from Plaid". `transactions.services.merge_duplicate(actor, synced, imported)` keeps
  the imported row (it takes the Plaid ID, date, pending flag and bank text, becomes source
  plaid and leaves its batch, so undo keeps it) unless only the synced row has the user's
  category, notes or a transfer link. Merging accounts (`banking/merge.py`,
  `AccountMerge` at `/banking/accounts/<pk>/merge/`, a button on manual accounts that have a
  same-currency Plaid account): `merge_into_plaid` moves transactions
  (`move_transactions`, unlinking transfers between the two), import batches and balances
  (dropping one on a date the Plaid account has), merges matched imported rows, archives the
  manual account, all in one transaction; refused while files wait for review or while the
  manual account has investment ledger rows (undo its activity files first; Plaid brings its
  own activity).
  Tests: `apps/imports/tests/` (fake files for every layout in `fixtures/`). The pipeline is: detect bank and layout,
  keep only transaction rows (date, description, amount) and drop headers and summaries before
  anything else, strip identifiers, clean the merchant, categorize, dedupe, then save `ImportRow`s.
  E-transfers get "E-transfer (sent/received)" as the merchant, so the counterparty's name stays
  only in the encrypted raw description. Merchant cleanup (`cleaning.clean_merchant`, v2) also
  drops a "BILL PAYMENT" prefix, processor prefixes (SQ *, TST-, SP *, PAYPAL *, PP*, FS *),
  store numbers, reference/confirmation/order codes (the word and a code with a digit), payee
  account numbers ("ACCT 123456789", "A/C XXXX1234"), masked numbers ("******1234"), phone
  numbers, long digit strings, a trailing city from a fixed list or city code (TOR, MTL, VAN...),
  province code or "(REFUND)"-style marker, and turns all-caps names into title case (known
  acronyms such as ATM stay): "TST-PIZZA NOVA 1234 TOR" is "Pizza Nova". `strip_identifiers`
  (stored bank text too) also drops digit groups of 5+ digits split by spaces or dashes
  ("12-3456", "416 555 0199"), except dates. Merchant names (not the stored bank text) also lose
  street addresses ("88 LARKSPUR CRES": civic number, up to three words, a street type) and
  every span the AI redaction scanner flags (`cleaning.drop_flagged`: postal codes, emails,
  long opaque codes and the rest), and trailing "*", "-" or ",". `cleaning.clean_name` gives
  Plaid's merchant names the same noise stripping.
  E-transfer labels (`transactions/labels.py`, writes in `transactions.services`):
  `cleaning.counterparty` finds the name after the e-transfer words (or after "Received
  from"/"Sent to", or before the e-transfer words), drops bank codes, words with digits and
  filler words (INTERAC, SENT, TO, AUTODEPOSIT...) and casefolds it; `labels.counterparty_hash`
  is its blind index, stored on every transaction (imports, syncs, synced updates, merges).
  "Label this person" on an e-transfer's page (`TransactionLabel`, POST
  `/transactions/<pk>/label/`) calls `set_label`: it fills the hash on older rows still on the
  default wording (`fill_counterparty_hashes`), creates the `MerchantLabel` (or renames the
  person's label) and sets the merchant of that person's rows on the default wording ("E-transfer
  (sent/received)", "Transfer (sent/received)") plus the row labelled from; a merchant the user
  typed stays. New rows take it through `LabelBook` (once per import or sync page, before
  categorization, so a rule learned for "Rent" categorizes them) and
  `create_imported_transaction` (a label set while a file waited for review). The Labels page
  (`/labels/`, Planning) lists each label with the rows that carry it (`label_rows`: the
  person's hash and the label as merchant); rename (`rename_label`) renames those rows and
  copies the old name's learned rule to the new one; delete (`delete_label`) puts the default
  wording back from the bank text. `manage.py backfill_merchants [--dry-run] [--email]`
  brings saved imported and synced rows up to v2 in one transaction per user: re-strips the
  stored bank text (and its hash), fills counterparty hashes, rewrites the merchant only while it
  equals what `legacy_cleaning.clean_merchant` (cleanup v1, frozen) makes from the stored text,
  applies labels, copies learned rules to new names, and prints counts only; idempotent. A file whose SHA-256 matches an earlier import (any
  account) is flagged. The user reviews, then confirms (rows become Transactions) or discards. Undo
  deletes a batch's transactions. Unknown layouts go to the column-mapping screen, never to an LLM.
  Column mappings (`parsers/mapped.py`): `parsers.parse(data, mappings=...)` tries the built-in
  layouts, then the user's `ColumnMapping`s as `MappedLayout`s (a header mapping by
  `header_hash` on any of the first 20 lines, one with no header row by the first line's shape).
  When nothing matches it raises `UnknownLayout` carrying a `Preview` (column names or "Column
  N", up to 3 example values per column with identifiers stripped, `guess()` for initial values);
  a file with neither a header row nor transactions on its first line is a plain error. The
  upload views answer with `MappingForm` (prefix `map`, rules from `ColumnMapping.clean`): the
  HTML page re-renders with it (the file is picked again), and the JSON endpoint returns its HTML
  (`imports/partials/mapping_fields.html`, IDs made unique per file by `panel`), which
  `imports.js` puts in the file's panel and posts back with the file. `create_batch(...,
  mapping=)` reads the file with the new mapping, refuses it if no rows come out, and saves or
  updates the mapping in the batch's transaction. Edit and delete at `/imports/mappings/`.
  PDF statements (`parsers/pdf.py`, pdfplumber on the bytes in memory, at most 60 pages):
  `parsers.parse` and `preview_of` sniff `%PDF-` and turn the file into lines of cells first
  (`pdf.read` gives a `Table`), so detection, mappings, the row cap and the skipped count work
  as for a CSV. The reader is generic, since no bank publishes its layout: letters more than
  0.15 of the font size apart are separate words (BMO's PDFs have no space characters), words
  are grouped into lines (tops within 3pt) and lines into cells (gaps over 1.6 median
  character widths). A header is a line without dates or amounts that names a date column and
  an amount, withdrawal/deducted or deposit/added column, itself or on the line just above (or
  a date column and two more, with a dated line under it); a two-line header's top words join
  the labels under them. On each page everything above
  the header is dropped; a page without one reuses the last columns; with no header anywhere
  only lines starting with a date are kept, split by gaps. Each line's cells go to the column
  they overlap most, else the nearest. A line with one cell that starts where the line
  above's cell in that column did, just under it, continues that description; footers start
  elsewhere. A row with an amount but no date takes the date of the row above (CIBC prints
  each date once). Dates ("Sep 26", "Sep26", ISO) become ISO (a missing year is the one that puts it on or before the
  latest full date on page 1, at most a year ahead, else today) and amounts plain signed
  numbers ("12.00 CR", "12.00-", "(12.00)", "–$12.00" with an en dash or minus sign are
  negative). `layout_for(table, debt)` builds a
  `PDFLayout` (a `MappedLayout` with a name and bank, skipping "Opening balance"/"Total"-style
  and "Closing totals"-style rows) from the labels: the transaction date over the posting date, a description column,
  then one amount column (sign flipped for debt accounts, where purchases print positive) or
  money out/in columns; balance columns are never read. No layout means the mapping screen,
  matched next time by the header's blind index. The bank (`bmo_pdf`, `cibc_pdf`,
  `wealthsimple_pdf`, else `pdf_statement`) comes from page 1's text; `parsers.bank_for`
  gives a parser value's bank. Unreadable, password-protected, text-less (scanned) and
  too-long PDFs are plain errors. `manage.py pdf_layout <file>` prints a statement's lines
  with positions and every digit and letter masked except table words (`KEPT_WORDS`, none of
  them common names) and month names just before a day, plus what the reader made of it, so
  real layouts can be checked without seeing their contents; `--output <file>` writes it as
  UTF-8 (Windows PowerShell's `>` re-encodes it). Confirmed against real BMO, CIBC and
  Wealthsimple chequing statements; credit card statements are assumed to share their bank's
  chequing layout until one is checked (a single amount column there flips sign as above).
  Test PDFs are drawn by reportlab (dev only) in `apps/imports/tests/pdfs.py`.
- **Plaid:** `apps/plaid_sync/client.py` is the only module that imports plaid-python, and every
  call takes the owner's own keys (`validate(environment, client_id, secret)`,
  `remove_item(credentials, access_token)`); there is no global key. It raises `Unreachable`
  (network, timeout, 429, 5xx) or `PlaidError` (Plaid's error type and code only, never its
  message). Keys (`plaid_sync.services`): `connect` and `replace_keys` check them with
  /institutions/get first and never store keys Plaid rejects; `UNAUTHORIZED_ENVIRONMENT` on
  Production saves them as `sandbox_only`. A new secret for the same client_id (compared in
  constant time against the stored one) keeps the items; another client_id needs the form's
  `disconnect` tick when items exist, then revokes them with the old keys after the new keys pass.
  `revoke_items` deletes each item in its own transaction as Plaid answers ("revoke" event, or
  "delete" with `plaid_error` when Plaid refuses) and stops on `Unreachable`, so a retry resumes.
  `delete_credentials` revokes, then deletes. The forms are plain `Form`s whose inputs never
  render a submitted key back. Pages at `/plaid/` (Bank connections: a card per environment
  with status, last-4 hints, Link an institution, Check again, Replace keys, Delete, then each
  linked institution with its accounts, Load accounts when it has none, and Disconnect; plus
  disconnected accounts). Link (`PlaidLink` at `/plaid/keys/<pk>/link/`; its GET never calls
  Plaid): `static/js/plaid_link.js` posts `step=token` (`services.link_token`: Transactions,
  Investments as an optional product, country CA, `days_requested=730`, the user's UUID as
  `client_user_id`, and `APP_BASE_URL/plaid/webhook/` when the base URL is https), opens Plaid
  Link, then posts `step=exchange` with the public token; both answer JSON. `link_item`
  exchanges it and saves the `PlaidItem` at once in its own transaction (Plaid already counts
  it), then `refresh_accounts` reads `/accounts/get` (institution, products, consent expiry
  and accounts) and creates an `Account` (source plaid) for each one not yet mapped, through
  `banking.services`; accounts already mapped keep the user's edits. `plaid_sync.mapping` maps
  Plaid's type and subtype (RRIF, LIRA, LRSP, LIF and similar as RRSP; RESP, RDSP and other
  investment accounts as non-registered; unknown types as other), strips identifiers from names
  (`imports.cleaning.strip_identifiers`), keeps an exact 4-digit mask as last4, and skips
  currencies other than CAD and USD. If the accounts can't load, the item stays with "Load
  accounts" (`ItemRefresh`). Disconnect (`ItemDisconnect`, `services.revoke_item`) revokes one
  item; its accounts stay, unlinked. Wealthsimple (Canada) is on Plaid (`ins_118273`).
  Sync (`plaid_sync/sync.py`): `sync_item(actor, item, budget)` asks `/transactions/sync` for
  one page at a time (500 rows, original descriptions and personal finance categories) while
  the `TimeBudget` lasts. The client reads that answer's JSON with `parse_float=Decimal`
  (plaid-python's models would make amounts floats) and keeps only ID, account, date, amount,
  currency, pending, pending ID, description, merchant name and category (never location,
  payment details, counterparties or the account owner). Each page is applied and the cursor
  saved in one transaction (added, then modified, then removed, then transfer links), so a sync
  cut short resumes from the last page; rows are matched by `plaid_transaction_id`, so a page
  applied twice changes nothing. On `TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION` the run
  restarts once from `pagination_cursor`. A page that fails validation is rolled back whole and
  reported. Added rows: Plaid's sign is flipped, rows for unmapped accounts or another currency
  are skipped and counted, the description goes through `strip_identifiers`, the merchant is
  Plaid's `merchant_name` through `clean_name` (else `clean_merchant`), and e-transfers or
  transfers between people get the user's label for that person or "E-transfer
  (sent/received)". Categories
  (`plaid_sync/categories.py`): an exact learned rule, then Plaid's category mapped to a default
  category name (source plaid; VERY_HIGH 0.95, HIGH 0.85, MEDIUM 0.70, LOW 0.50; income needs
  money in; nothing if the default was renamed, archived or changed kind; an e-transfer is never
  put in Transfer from Plaid's word alone), then a partial learned rule or a keyword rule
  (`Categorizer.exact`/`inexact`). A posted row whose `pending_transaction_id` is stored updates
  that row in place (`update_synced_transaction`: ID, pending, date, amount, description), keeping
  the user's merchant, category and notes; modified rows do the same; removed rows go through
  `delete_imported_transaction`. A moved transfer half is unlinked. After added and modified
  rows, each new row that `dedupe.matches` pairs with an imported row in its account (every
  synced row in the window takes part, so an older synced duplicate blocks it) is merged into
  it (`merge_duplicate`; counted as merged, not added). Transfers: a new row is
  linked (`mark_transfer(..., source=rule)`) to an unpaired opposite amount in another account
  within 5 days only when one of the two looks like a transfer (Plaid's TRANSFER_IN/OUT or
  credit card payment, or a transfer category), neither is settled, each is the other's one
  closest match and the user hasn't dismissed the pair; then `transfers.link_sure`. `ITEM_LOGIN_REQUIRED` sets the item to login_required, other `ITEM_ERROR`s to
  error, and a later successful page back to login_required or error items only (a webhook's
  pending_expiration or revoked stays); errors carry Plaid's code only. Triggers: Sync
  now (`ItemSync`, POST, 120s) per institution on Bank connections, and the dashboard's
  `hx-post` to `/plaid/sync/stale/` on load (`sync_stale`, 60s, connected keys only), which syncs
  items not synced in 24 hours, asked for by a webhook (`sync_requested_at`), or still waiting
  for history and not tried in 10 minutes (`is_stale`; login_required items wait), and answers a notice with a Refresh link
  (`plaid_sync/partials/sync_notice.html`) only when something changed or failed.
  Reconnecting (Link update mode, never remove-and-relink): `PlaidItem.reconnect_reason` is
  login_required, revoked, expired (consent past) or expiring (pending_expiration, or consent
  ending within `EXPIRY_WARNING`, 7 days, so items without webhooks are warned too); `error`
  isn't one (Sync now usually clears it). `models.needs_reconnect()` is the same rule as a
  filter, and `plaid_sync.context_processors.reconnect_banner` (one query) feeds base.html a
  warning per item with a Reconnect link on every signed-in page but the Reconnect page itself.
  Not updating (Milestone 14): Plaid answers 200 with cached data while its updates from the
  bank fail, so `sync_item` also calls `/item/get` (`client.get_update_status`, free) right
  after `/accounts/get` and saves the four update times; if `/item/get` fails the sync goes on
  and the last known times stay. `PlaidItem.is_not_updating` (and the `models.not_updating()`
  filter) is true when, for either product Plaid reported on, the last failure is newer than
  the last success (or there's no success), or the last success was more than `UPDATE_OVERDUE`
  (3 days) old when Plaid last answered `/item/get` (`update_status_checked_at`, saved with the
  times; counted from that answer, not from now, so an item the app stopped syncing because
  its keys stopped working or the cron was down isn't blamed on Plaid). The same context processor query also returns
  `not_updating_items` (not updating and not needing a reconnect) for a second, warning-only
  banner on every signed-in page but the guide, linking Plaid's Item Debugger and the guide's
  `#guide-stale` section; it's never a reconnect reason or a status. Bank connections shows a
  "Not updating" badge and "Plaid last updated this bank on ..." (`plaid_updated_at`: the
  transactions time, else investments), and an account page a badge and a "Plaid last
  updated" row.
  Bank-wide outages (Milestone 14): when a sync leaves an item not updating, `_check_institution`
  calls `/institutions/get_by_id` with `include_status` (`client.get_institution_status`, free)
  unless one of the user's items at that `institution_id` was checked within
  `INSTITUTION_CHECK_EVERY` (1 day), and saves `status.transactions_updates` (success rate,
  status, refresh interval) on all of them. Unreachable leaves nothing (the next sync retries);
  a PlaidError still counts as the day's check with an empty report. `sync_item` refreshes
  these four fields before saving the item, so a copy loaded earlier (the cron) can't undo a
  sibling's save. `PlaidItem.institution_failing` is true when the report is under
  `INSTITUTION_STATUS_SHOWN_FOR` (2 days) old and the success rate is below `LOW_SUCCESS` (0.8),
  or the status is DEGRADED/DOWN, or the refresh interval DELAYED/STOPPED; the not-updating
  banner and Bank connections then say Plaid reports the bank failing for everyone (the rate as
  a whole percent), so it isn't the user's login. The context processor stays one query.
  `PlaidReconnect` (`/plaid/items/<pk>/reconnect/`, Link CSP, GET never calls Plaid) reuses
  `plaid_link.js` (its root's `data-finishing` sets the last step's text): `step=token` calls
  `services.reconnect_token` (`client.create_update_link_token`: the item's access token, no
  products, the webhook URL when https, which also sets it on the item); Plaid refusing a
  revoked item answers that only a new link can fix it (Disconnect, then Link an institution;
  nothing is removed automatically). `step=exchange` needs Link's public token only as proof
  Link finished (update mode keeps the access token, nothing is exchanged), then
  `services.finish_reconnect` reads `/accounts/get` (`_get_accounts`/`_save_accounts`, shared
  with `refresh_accounts`: consent expiry refreshed, newly shared accounts added) and only
  when Plaid answers sets the item ok and `sync_requested_at`; otherwise the status stays.
  Bank connections shows each item's reason and a Reconnect button (primary when needed)
  while its keys are connected. Account selection in update mode is off.
  Balances and investments: `sync_item` first reads `/accounts/get` (Plaid's cached balances,
  not the billed `/accounts/balance/get`; the client reads it as Decimal JSON), updates the
  item's products and consent expiry and its update times (`/item/get`, below), and
  `balances.record_balances` saves a `BalanceSnapshot` (source plaid) for each mapped account
  in its currency: `current` (the amount owed for debt, the total value for investments), or
  `available` for a cash account without one. These are cached, so the snapshot is dated by
  `balances.balances_as_of(item)` (Milestone 14 task 3, ISSUE-2): the local date of Plaid's last
  successful update (`plaid_updated_at`: transactions, else investments; never after today);
  with only failures reported, the item's link date; with no times at all (a new item, or
  `/item/get` never answered), today. A balance is skipped when the account's newest snapshot
  is for a later date, or is a hand-entered one for the same date saved after Plaid's update
  (or Plaid's time is unknown); a Plaid snapshot for the same date is replaced. If `/item/get`
  fails, the sync re-reads the stored times rather than the cron's preloaded copy. Sync never
  adds accounts (Load accounts does, and records balances too, by the same rule). If that
  call fails the sync stops there. After transactions catch up, items with the `investments`
  product run `investments.sync_investments`: `/investments/holdings/get` becomes today's
  `HoldingSnapshot` for each investment account (and any other account Plaid says holds
  something), lots of one security added together, other currencies skipped; then
  `/investments/transactions/get` reads from 730 days ago (first time) or a week before
  `investments_synced_through`, 500 rows per offset page while the budget lasts, saving rows by
  Plaid's ID with the sign flipped. The date moves on only after a whole range, so a cut-short
  run repeats harmlessly. `PRODUCT_NOT_READY`, `NO_INVESTMENT_ACCOUNTS`,
  `PRODUCTS_NOT_SUPPORTED` and `ADDITIONAL_CONSENT_REQUIRED` mean nothing to read yet; other
  errors go through the same item status handling. `PlaidItem.holdings_status` (unknown, ok,
  unavailable) records whether Plaid provides holdings: ok after a holdings read, unavailable when
  the item lacks the investments product or holdings answer PRODUCTS_NOT_SUPPORTED or
  ADDITIONAL_CONSENT_REQUIRED (CIBC has no Investments in Plaid), and the account page says the
  bank doesn't share holdings instead of an empty state. The sync summary counts new investment
  transactions (which make it "changed"), balances and holdings. A new secret for the same client_id keeps the items;
  switching to another client_id revokes the old items first.
  Webhooks (`plaid_sync/webhooks.py`, `views.webhook` at `/plaid/webhook/`: POST only, CSRF exempt,
  `@login_not_required`, 64 KB max): the unverified body is read only for `item_id` (an active
  owner's item), then `verify` checks the ES256 JWT in `Plaid-Verification` with PyJWT: the header
  must say ES256 and carry a plain `kid`, the key comes from
  `client.get_webhook_verification_key` on the item owner's keys (cached an hour per environment,
  refused once `expired_at` passes; Plaid failing leaves it unverified, so Plaid's retry asks
  again), `iat` within 5 minutes (1 minute ahead allowed) and `request_body_sha256` equal to the
  raw body's SHA-256 (`hmac.compare_digest`). Anything unverified gets the same bare 400 and
  nothing is stored. Verified: a `WebhookEvent` (codes cut to Plaid's shape), then
  TRANSACTIONS SYNC_UPDATES_AVAILABLE, HOLDINGS and INVESTMENTS_TRANSACTIONS DEFAULT_UPDATE set
  `sync_requested_at` and run `sync_item` for 6 seconds (`SYNC_SECONDS`; Plaid waits about 10)
  unless the item is login_required or revoked or its keys aren't connected; ITEM ERROR sets
  login_required (ITEM_LOGIN_REQUIRED) or error, PENDING_EXPIRATION and PENDING_DISCONNECT set
  pending_expiration and the consent expiry when given, USER_PERMISSION_REVOKED and
  USER_ACCOUNT_REVOKED set revoked, LOGIN_REPAIRED sets ok; other codes are only recorded. A
  sync clears `sync_requested_at` when it catches up, unless a newer request arrived meanwhile.
  Answers 200 when handled. The webhook URL is set on items at Link only when `APP_BASE_URL` is
  https, so items linked over http locally get no webhooks. Dev with ngrok: run
  `ngrok http 8000`, set `APP_BASE_URL` to the https ngrok URL and add its host
  to `DJANGO_ALLOWED_HOSTS` (with localhost and 127.0.0.1), restart runserver, link a Sandbox item, then
  fire one with `/sandbox/item/fire_webhook` (e.g. SYNC_UPDATES_AVAILABLE) and watch for a
  `WebhookEvent`; a new ngrok URL means relinking (or `/item/webhook/update`, not built yet).
  Tests: `apps/plaid_sync/tests/test_webhooks.py` signs tokens with a throwaway P-256 key.
- **AI gateway:** `ai.gateway.call(user, task, messages, tools=, max_tokens=, json_output=,
  response_schema=, deadline=, reasoning=)` is the only path to an LLM; `tests/test_import_guards.py` fails if
  anything outside `apps/ai/providers/` imports an LLM SDK. Messages are
  `{"role": system|user|assistant, "content": str}`, tools `{"name", "description", "parameters"}`;
  a tool conversation adds `gateway.assistant_message(result)` (an assistant turn with
  `tool_calls: [{"id", "name", "arguments": dict}]`) and `gateway.tool_message(call, content)`
  (`{"role": "tool", "tool_call_id", "name", "content"}`, which must answer an earlier call). The
  OpenAI-compatible adapter sends them as function tool calls and "tool" messages, the Anthropic
  adapter as tool_use blocks and tool_result blocks in one user turn. The scanner checks every
  part except the providers' own tool call IDs (opaque tokens that look like API keys).
  Steps: AI on (else `AIOff`), route (`services.model_for`, `routing.pick`: the user's pick while its
  key works and offers it, else the best model the default provider's key offers (`best_model`:
  `MODELS` in order, filtered by `offered_models`), except chat and proposals without a pick go to
  Cloudflare first when the default is Groq and the user has a working Cloudflare key
  (`FAST_FIRST`); no key: `NoKey`), `routing.max_tokens(task, asked)`
  (never above the task's cap), monthly cap (used + estimated input + max_tokens; `OverCap`),
  scanner on messages and tools (`Blocked(kinds)`: an `LLMCallLog` with the kinds only, no
  payload, and one warning line with user ID, task and kinds), pacing
  (`ratelimits.wait_seconds(user, provider, model, estimated input, max_tokens)` from what the
  last response's headers said: a wait of up to `max_wait` (default 20s) that leaves `reserve`
  (default 5s) of the `TimeBudget` is slept, after `on_wait(seconds, reason)` is told, a longer
  one raises `RateLimited` without sending, logged `rate_limited` with error `paced`; its
  `reason` comes from `wait_reason(provider, bucket)` with the bucket `ratelimits.wait_for`
  names: "Your Groq plan allows 8,000 tokens a minute, …"),
  then the adapter (`providers.adapter_for(provider)(provider, key, account_id, ProviderRequest)`
  returning a `ProviderReply`; `ProviderRequest.reasoning_effort` is set from `reasoning` only
  where `routing.reasoning_effort` allows: Groq's `openai/gpt-oss-*` and Cloudflare's
  `@cf/openai/gpt-oss-*`). Every reply's and 429's
  `limits` (`ratelimits.parse_headers`: `x-ratelimit-{limit,remaining,reset}-{requests,tokens}`,
  `anthropic-ratelimit-{requests,tokens,input-tokens,output-tokens}-*`, `retry-after`) are
  remembered in the cache (`ai-ratelimit:<user>:<provider>:<model hash>`, until they reset;
  LocMemCache in development, DatabaseCache in production from Milestone 6); buckets refill
  evenly until their reset, so a call waits only for the tokens it needs. 429s retry twice
  (Retry-After or 1s/2s, never over `max_wait` or past the caller's `TimeBudget` minus
  `reserve`, `on_wait` told first; `_sleep` is
  patched in tests), then `RateLimited(provider, resets_at)`, whose message names the provider
  and the reset time ("Groq's rate limit is used up for this minute. Try again after 10:32
  a.m."). **Fallback:** a `RateLimited` whose reset is over `DAILY_WAIT` (15 minutes) away
  (`gateway.is_daily`; an unknown reset doesn't count; Cloudflare's daily allocation, error
  code 4006 in a header-less 429, is read as a retry-after until 00:00 UTC by the adapter) is
  retried once on
  `routing.fallback(provider, model, task)` (Groq ↔ Cloudflare only, `routing.FALLBACKS`; the
  same weights per `SAME_WEIGHTS`, else the best model the other key offers; Anthropic
  never) when the user holds a working key for it: its own cap check and `max_tokens`, the same
  payload (one scanner pass), every row logged with `fallback_from`, `Result.fallback_from`
  set. A primary's paced daily refusal isn't logged when a fallback can take it, so while
  Groq's day is used up (remembered by `ratelimits`) calls go straight to Cloudflare with one
  row each. Both used up: the `RateLimited` that frees first is raised. `model_override` (the
  eval) never falls back. One provider's attempt is `gateway._Attempt.run`. Chat turns, kept
  `PendingTurn`s, proposals, suggestions and check-ins get it through `call`.
  `gateway.route(user, task)` gives the (provider, model) a call would use. A refused key is
  marked invalid (`services.mark_invalid`, system actor) and raises `KeyRejected`; other failures
  `ProviderFailed`. Tool-call arguments and JSON answers go through `ai/schema.py`
  (`InvalidOutput`). Every call logs an `LLMCallLog` (redacted payload/response) and counts in
  `AIUsage`. Errors carry a `message` fit to show. Returns `Result(text, provider, model,
  tokens_in, tokens_out, log_id, tool_calls=[ToolCall(id, name, arguments dict)], data,
  fallback_from)`. The OpenAI-compatible adapter sends an assistant tool-call turn with no text
  as `content: null`, but `""` to Cloudflare (it refuses null there with an HTTP 400).
  Adapters pass the user's key and an explicit base URL (SDK environment fallbacks never apply),
  turn SDK retries off and map SDK errors to `providers.RateLimited/KeyRejected/Unreachable/
  ProviderError`. The AI activity page (`/ai/activity/`, linked from AI settings) shows this
  month's tokens against the limit (editable there) and the last 50 calls, with blocked ones
  as "Looked like: card number, …" (`scanner.LABELS`), never payloads. Tests:
  `apps/ai/tests/test_gateway.py` (`fake_llm` fixture: scripted replies or provider errors per
  call, `ai_user` fixture), `test_providers.py` (the real SDKs over an `httpx2.MockTransport`),
  `test_ratelimits.py`.
  The activity page filters by All, Chat or Suggestions (`?task=`).
  `gateway.model_override(provider, model)` (a context manager, DEBUG only, else
  RuntimeError) routes every call in its block, any task, to that model with the user's own
  working key for that provider (NoKey without one, never another provider's); everything
  else in `call` is unchanged. Only the AI eval uses it.
- **Redaction scanner:** `ai.scanner.scan(payload)` walks strings, numbers and dict keys in
  nested dicts/lists and returns `Finding(kind, start, end, path)`s, never the matched text;
  `kinds()` gives the pattern types to log, `redact_payload()` a copy with each match replaced
  by `[REDACTED:<kind>]` (it scans clean). Kinds, in overlap priority: plaid_token, api_key
  (Groq/Anthropic/OpenAI/GitHub/AWS/Slack prefixes, Bearer, 32+ char opaque tokens with letters
  and digits, 24+ hex), email, card_number (13-19 digits passing Luhn, contiguous or grouped,
  found inside longer digit runs too), sin (9 digits passing Luhn, or labelled "SIN"),
  transit_institution (12345-001, 001-12345, 0 + 8 digits, or labelled transit/institution/
  branch/routing), postal_code (Canadian, US ZIP+4), phone (North American, 555-0199,
  international +), long_digit_string (7+ digits, dash-joined groups of 7+ except dates,
  space-joined groups of 3+ digits totalling 12+). Passes: ISO dates, decimal amounts, short
  numbers, UUIDs, URL paths. Tests: `apps/ai/tests/test_scanner.py`.
- **AI data:** prompts are built only from cleaned fields: date, cleaned merchant, amount,
  category, aggregate totals, budgets, account type, currency and balance (never names or
  numbers), the `FinancialProfile` (goals, income periods, planned expenses, preferences) and the
  messages the user types in chat. Merchant text is treated as untrusted input. Builders read
  stored rows only through `ai/prompt_data.py` (`transaction(row)` for a Transaction or
  ImportRow: date, merchant, amount, currency, category name; `account(account)`: type,
  currency, latest balance; for the chat, `accounts_overview`, `spending`, `budgets`,
  `income_expenses`, `holdings` (by security type only, never names or tickers),
  `transaction_search` (saved rows through `transaction`, plus kind, count and per-currency
  totals) and `financial_profile`, and `checkin` (a check-in's numbers minus the cards' titles
  and texts: each card's kind and figures only) and `monthly_summary` (a summary's numbers without goal,
  fund, recurring expense or merchant names), all CAD Decimal sums from networth, budgets.summary and
  insights.charts, as strings), never a model's fields directly. A person-to-person processor's
  row (PayPal, Venmo, Cash App, Wise, Zelle, Apple Cash, Revolut: `cleaning.p2p_processor` on
  the bank text and merchant) goes out with only the processor's name as its merchant, since
  its text can carry a person's handle; the app still shows the cleaned merchant.
- **AI suggestions:** `ai/suggestions.py`. Queued: import rows waiting for review with
  `ai_checked` false and saved transactions with no `Suggestion`, when uncategorized or only
  holding a rule/Plaid category below `LOW_CONFIDENCE`; never duplicates, transfer matches,
  linked transfers, or user, learned or AI categories, nor a row in a pair waiting on the transfers
  page (`transfers.undecided_ids`); a bare e-transfer is never offered an income category.
  `pending_count` is the header's count. `run(user, budget, group=, saved=)`
  takes up to `BATCH_SIZE` (40) merchant groups from the next `FETCH_ROWS` (1,000) queued rows
  while at least 10s of the budget are left (`group_rows`: same cleaned merchant as sent, money
  in or out and currency share one question about the group's first row, and the answer is
  saved on every row of the group, each row's category re-checked by `_category` and name by
  `tidy_name`; rows `wants_name` refuses, such as processor rows, transfers between people and
  "Unknown", are a group of their own): groups whose first row's
  merchant now has an exact learned rule, or whose `prompt_data` the scanner flags, are marked
  looked at without asking; the rest go in one `categorize` call (`_suggest`: compact JSON with
  `categories` as `{"expense": [names], "income": [names]}`, `columns` and `rows` as arrays of
  prompt_data fields, and `rename`, the ids that may get a name per `wants_name`: not processor
  rows, transfers between people or "Unknown"; strict `{"rows": [{"id", "category", "name"}]}`,
  `tidy_name` checks each name; reasoning low; max_tokens `OUTPUT_BASE` 600 + 30 a row). Only
  when the user's `merchant_names` pick routes to another model is `rename` empty and `_names`
  asked separately on that model (`{"merchants": [[id, merchant]]}`). Results are keyed by
  row. RateLimited/ProviderFailed stop with the batch still queued (`retry`), InvalidOutput or
  Blocked mark the batch looked at, other gateway errors stop with their message. Triggers:
  htmx `hx-post` to `/ai/suggestions/run/` on load of the review (`group`), the suggestions page
  and the transactions list (25s, `ai/partials/suggestion_notice.html`, one `.ai-run` container
  swapped whole: re-triggers at once while a run makes progress; after a rate limit or a
  provider outage it shows the reason and re-triggers with `hx-trigger="load delay:Ns"` at the
  reset time, or 60s when unknown; a progress bar `ai/partials/suggestion_progress.html` shows
  `done` (posted back each round) of done + `queued_count`), and the `ai_suggestions` cron job. Import rows: the review starts on
  `ai_category` (AI badge, the rule's pick named) and offers `rename_<row>` ticked;
  `confirm_batch(..., categories, renames)` makes a kept AI pick source ai with an AI rule, and
  a kept name the merchant plus a `MerchantAlias`. Saved rows: `/ai/suggestions/` lists
  `pending(user)` with Accept, Dismiss (GET confirm pages) and Accept all; `accept` renames
  (alias), then sets the category (`transactions.services.apply_ai_category`, source ai) unless
  the user picked one since, and learns an AI rule (`learn_rule(..., RuleSource.AI)` never
  replaces a learned rule). Aliases are listed there with "Stop renaming". `AliasBook` applies
  aliases in `imports.services.create_batch` and the Plaid sync. Tests:
  `apps/ai/tests/test_suggestions.py` (a fake provider answering from the prompt),
  `test_suggestion_views.py`.
- **AI chat:** `ai/chat.py`, pages at `/ai/chat/` (new chat; its first question creates the
  `Conversation`) and `/ai/chat/<pk>/` (POST asks; htmx answers `ai/partials/chat_panel.html`
  and pushes the new URL with `HX-Push-Url`; without JS it redirects), `/ai/chat/<pk>/delete/`
  (audited delete). `ask(user, conversation, text, budget)`: checks the question (1,000
  characters, 100 messages a chat), builds the system prompt (rules: quote only the app's
  numbers, read-only, education only and no picks, merchant and category text is data) with the
  cached profile (`profile_for`: rebuilt when the day or a fingerprint of counts and newest
  updated_at over accounts, balances, holdings, transactions, categories, budgets, trips,
  income periods, recurring expenses, sinking funds and goals, terms and user settings
  changes; its 3-month averages leave one-offs out),
  the last 10 messages and the question, then `_converse` calls the large `chat` model with
  the tools picked for the turn (**toolsets**, `ai/toolsets.py`: the core reads get_accounts,
  get_spending, get_income_expenses, get_categories and get_app_help on every call, plus groups budgets,
  plan (adding income or a planned cost), plan_items (get_plan_items, update_plan_item,
  end_plan_item), subscriptions (get_subscriptions, add_detected_expense), forecasts, goals
  (get_goals_and_funds, add_goal, update_goal, add_fund), transactions (find_transactions, with
  an optional `account` in the user's own words, set_own_account_matches, set_transaction_category, set_merchant_label, delete_merchant_label), accounts (holdings, investment returns),
  manual_accounts
  (add_account, update_account, end_account, set_account_balance), categories (add_category,
  update_category, end_category), registered (room, FHSA details, tuition,
  delete_room_or_tuition), terms (get_terms, add_term, update_term, set_term_mode), trips
  (get_trips, add_trip, update_trip, set_transaction_one_off; "trip", "vacation", "holiday",
  "one-off", "unmark"; "one-off" picks transactions too, for find_transactions' refs) and deletes
  (delete_item; "delete", "remove", "get rid of", "erase"); income and planned-cost words pick
  both plan groups, except in a delete question, where the words leave `plan` (the adds) out;
  pages accounts → manual_accounts, holdings → accounts, categories → categories, labels →
  transactions, trips → trips; `toolsets.candidates` orders
  them by a `use_tools` request, the page the chat was opened from (`?from=<page>` on
  `/ai/chat/`, or the assistant panel's page key, kept as the form's hidden `page`,
  `toolsets.PAGES`), the question's words
  (earliest mention first) and toolsets the chat's last 5 answers used (`ChatMessage.toolsets`,
  newest first); `chat.pick_toolsets` adds them in that order while the gateway's estimate of
  the first call's messages and tools plus Groq's 2,000 max_tokens stays within 6,500
  (`PROMPT_BUDGET`); `use_tools(toolset)` re-picks with that group first for the next call and
  is always honoured; the picks, their inputs and the toolsets used ride in a PendingTurn's
  state; `test_toolsets.py` checks every combination and each group alone against a profile of
  `PROFILE_ALLOWANCE` (1,100) tokens and a full-length question (each set of groups is
  estimated once, so the check stays fast as groups grow), and the leak tests check the
  richest planted profile is within it) out of `TOOLS` (get_accounts, get_spending, get_budgets, get_income_expenses, get_week_tightening, get_runway,
  get_goals_and_funds, get_plan_items, get_categories, get_subscriptions, get_contribution_room, get_scenario, get_holdings,
  get_investment_returns,
  find_transactions, get_trips; strict schemas, none writes; the tools that return averages
  (get_income_expenses, get_week_tightening, get_runway, get_scenario, get_terms) take an
  optional boolean `include_one_offs` (default false, `_include_one_offs` refuses anything else)
  and their results carry `one_off_spending_left_out_of_averages` (or `..._counted_in_averages`)
  `{amount_cad, made_up_of}` when there were any, never a trip's name (`prompt_data._one_offs`);
  get_income_expenses' months stay actual; the prompt says to name what an average left out;
  `get_scenario` (`months` 3/6/12, 1 to 8
  `changes` of type set_category, cut_category, habit, add_expense, one_off,
  cancel_subscription by get_subscriptions' merchant, add_income, pause_income: all income)
  turns its changes into the Scenarios page's query (categories by name to the user's own
  top-level expense categories), checks them with the page's own form, and sends
  `prompt_data.scenario`: extra saved vs recent spending and vs the plan first, the changes in
  words (category names and amounts, never an item's label), both baselines' totals and each
  month's change. Its label is `{"label", "url"}`: the page link with the inputs, kept in
  `ChatMessage.tools_used` and shown under the answer ("Open this scenario"), never sent to
  the model; `get_investment_returns` (no arguments) sends `prompt_data.investment_returns`
  from `banking.returns.for_user`: the pooled `total` first (accounts counted, gain and %,
  annual XIRR % or null, value, net money put in, dividends and interest, fees and tax, since,
  value as of), then each active investment account labelled by type ("TFSA", or "TFSA 1"/"TFSA
  2" by when added, sorted by type) with its currency, the same figures and the module's own
  generated notes, or `no_return_because`; never a name, institution, number or security;
  `get_contribution_room` (optional `year`, 2009 to next year)
  sends `prompt_data.contribution_room`: per type shown, left first, then room, its basis in
  words, contributed, the warning's text, TFSA withdrawals, the RRSP period and FHSA lifetime
  totals, never an account's name or the room's note; `get_subscriptions` sends `prompt_data.subscriptions`: the confirmed subscriptions'
  count and monthly and yearly totals first, then each one's merchant, category, amount,
  frequency, monthly equivalent, dates, price change and no-charge-lately flag, then the
  detected candidates; a merchant name comes only from a matching charge as `transaction`
  sends it (a processor's name alone), never a recurring expense's typed label or merchant;
  `get_goals_and_funds` sends `prompt_data.goals_and_funds`: this month's and this week's
  totals first, then each active goal and fund (soonest first) with its kind first (a goal
  then its `ref`), target, date, saved, per month and week, status and the even-path
  amount (a fund's frequency last), never a goal's, fund's or account's name; `get_runway` sends `prompt_data.runway`'s totals,
  never account names, with a ready `answer` in words as its first key, since live runs
  quoted the no-income figure instead, and the prompt says to lead with it; with term mode on,
  `tools_for(user)` adds `get_terms` and `update_term`: `prompt_data.terms`, each term's ref,
  kinds, dates and totals only, never a term's or item's name, the current or next school term
  first, and `run_tool` refuses it with term mode off; get_subscriptions' detected charges
  carry a `det-` ref for add_detected_expense; `get_trips` sends `prompt_data.trips`: at most 12
  trips newest first (ref, name (`_typed_label`: null when the scanner flags it; your
  decision), dates, days, past/under way/coming, the one-off spending and count its dates leave
  out, `trip_totals`), then the last 12 months' one-offs (amount,
  `unnamed` description, the newest 10 with "txn-" refs and a one-word `why`, never "In trip:
  <name>", and how many the user kept in), or `{"error"}` with none of either) plus the propose tools, and runs each read
  call through `run_tool` (a bad date goes back as `{"error"}`) and each propose call through
  `proposals.draft` (kept as a draft, at most 10 a turn, saved with the answer) for at most 5 rounds, each started only with 65s of the
  200s `TimeBudget` left. The tool results before the last round end with `LAST_STEP` (answer now);
  out of rounds, drafts are kept with a line from the app, else `ChatError(OUT_OF_STEPS)`; out of
  time, `OUT_OF_TIME`. Calls ask Groq for max_tokens 2,000 (`routing.Task.provider_max_tokens`)
  and pass `max_wait=MAX_TURN_WAIT` (15 min), `reserve=SECONDS_PER_CALL` (65s) and the page's
  `on_wait` (`chat.wait_notifier(user, key)`: cache `ai-chat-wait:<user>:<key>`, read by
  `current_wait` for `/ai/chat/wait/<key>/`, JSON `{waiting, seconds, reason, words}`, no-store).
  A `RateLimited` (paced or after retries) ends the request with a `PendingTurn` and returns
  `Waiting`; running out of time after progress does too, resuming at once. `chat.resume(user,
  pending, budget, on_wait)` takes a lease (`lease_until`; a held turn returns `Waiting(busy)`),
  reloads the state (drafts re-checked by `proposals.load_draft`, dropped if they no longer hold)
  and carries on; `chat.cancel` deletes it and gives the question back. A wait ending more than
  `MAX_TURN_WAIT` after the question, or any other gateway error, is `ChatError` (with
  `.question`) and the waiting turn is deleted; nothing is saved; the textarea keeps the text.
  `ask` refuses a second question while one waits in that chat. Page: the panel shows the
  waiting question and, instead of the form, the notice (`.chat-wait`, Alpine `chatWait`:
  reason, a visual countdown, a polite live region updated at the start, every 15s and at the
  end, "Try now" and "Cancel question" posting to `/ai/chat/turns/<pk>/`, `action=cancel`) and
  a hidden `hx-post` with `hx-trigger="load delay:Ns"` at the reset (5s when busy). The same
  notice, hidden, sits above the form; while any htmx request from the panel is open, chat.js
  polls the wait URL every 2s (the form posts its `turn` key; a resume uses the turn's id) and
  shows a wait inside that request. `/ai/chat/turns/<pk>/` GET shows the turn's chat. The saved answer lists the tools
  used, any number not found in the profile or tool results (`unverified_numbers`, ignoring
  small whole numbers and years) and an education-only note when the question or answer is
  about investing (`touches_investing`); the page always shows `INVESTMENT_NOTE`. Answers render
  through `chat_text` (escape, then paragraphs, bulleted and numbered lists and bold only). Tests:
  `apps/ai/tests/test_chat.py`, `test_chat_views.py`.
- **App help:** `ai/apphelp.py`: `TOPICS` (fixed text, its links, and `asks`, the short questions it
  answers). `chat.ask` first refuses a question holding a key (`KeyPasted`; the page empties the box),
  then, outside the setup chat, answers one `apphelp.find` matches with no AI call (`_instant`, shown
  as "Copia" with buttons); `find` leaves amounts, money words, two topics and more than 24 words to
  the AI, whose `get_app_help(topic)` returns the same text (`prompt_data.app_help`). Links
  (`Topic.links`, by the keys saved and the providers named) go in `tools_used`, never to the AI.
  Settings pages send the panel the page key `settings`, whose starters are about the app. Tests:
  `apps/ai/tests/test_apphelp.py` (also checks the quoted button names against the pages).
- **Own-account transfers:** `transactions/transfers.py`: `possible(user)` pairs opposite amounts in
  the same currency, two accounts, within `TRANSFER_DAYS` (5) and two years back, scored by
  `_evidence` (same counterparty; both read as moved; same day), ties left out; `undecided_ids`,
  `mark(actor, pairs)`, `link_sure(actor, user)` (both halves transfers already, or the user marked
  the same two sides before; run after an import and a sync). Page `/transactions/transfers/`
  (`TransferList`: mark all, one, or "Not a transfer"), linked from Transactions, a transaction's
  page, suggestions, the import recap, Home's "Needs you" and the palette. In chat,
  `set_own_account_matches(from_account, to_account)` proposes them: `banking/lookup.py`
  `accounts_called(user, text)` matches the user's words to accounts by bank, name or type; the card
  names them (`preview.private_rows`), the AI gets a count. Tests:
  `apps/transactions/tests/test_transfers.py`, `apps/banking/tests/test_lookup.py`,
  `apps/ai/tests/test_own_transfers.py`.
- **Names in answers:** `refs.stand_in(row)` gives the AI "{goal-kqmzrtwp}" for a goal, fund, account,
  term, bill or pay, and `refs.with_names(user, text)` puts the name in when an answer is
  shown (`ChatMessage.shown`); the stored text keeps the stand-in. `ai/words.py` writes
  amounts, periods and lists for the `answer` a tool returns; `insights/afford.py` answers "can I afford
  it" from Home's figures (`get_safe_to_spend`).
- **AI trouble:** `ai/health.py` finds a refused key or a used-up monthly limit (a note from 80%) and the
  button that fixes it, on every page with a question box, and says what the limit is worth in questions.
- **Assistant panel:** with AI on, every signed-in page except the `/ai/chat/` pages (they
  hold the chat: one `#chat-panel` a page) and the Plaid Link pages (their own CSP) gets the
  chat docked on the right (`ai.context_processors.assistant` sets `dock`). base.html puts an
  Ask link at the top of `<main>` (`href="/ai/chat/?from=<key>"`, so without JS it opens the
  Assistant page) and `<aside id="assistant-dock">`, whose body loads `/ai/panel/?from=<key>`
  by htmx the first time it shows (`hx-trigger="intersect once"`). The key is
  `nav.page` from `core.navigation` (each `Tab` has a `page`; Categories and Labels come from
  `SETTINGS_PAGES`), always one of `toolsets.PAGES`, never page content.
  `/ai/panel/` (`ChatDock`) is the chat page's chat (`_ChatView`, same `chat.ask`, limits,
  waits and proposal cards) rendering `chat_panel.html` with `dock=True`: forms post to
  `/ai/panel/`, waiting turns to `/ai/panel/turns/<pk>/` (`ChatDockTurn`, an owned
  `ChatTurn`), no `HX-Push-Url`. The chat it continues is `session["ai_panel_chat"]`, looked
  up among request.user's own conversations on every request and forgotten when it isn't
  one; a question or resume keeps the chat it ended in. The panel shows "New chat" (POST
  `/ai/panel/new/`: forgets the session's chat, keeps the chat itself) and "Open full page"
  (the chat, or `/ai/chat/?from=<key>`). Without htmx `/ai/panel/` redirects to the full
  page. An empty panel shows its section's starters (`toolsets.STARTERS` by
  `toolsets.SECTION_OF[key]`, Home's for no key): `type="button"`s that fill the box and send
  nothing. `static/js/dock.js` (Alpine `dock` on `.app`): the Ask link toggles it
  (`aria-expanded`, Space too), focus goes to the question box (the panel itself on phones)
  and back to the opener on Close or Escape; open state in `localStorage`
  (`assistant-open`, try/catch) reopens it after a navigation except as a sheet. Layout
  (app.css, "Assistant panel"): at 1200px and up `.app.dock-open` adds a `--dock-width`
  column and the page narrows; 900-1199px it's fixed over the page's right edge; under 900px
  the Ask link hides, the bottom bar's Assistant item opens it (`openFromNav`) as a
  full-screen sheet with `role="dialog" aria-modal="true"` and the rest of `.app` `inert`.
  Beside or over the page it's a plain labelled region, so keyboard users move freely
  between the two. Proposals in the panel: `chat_panel.html` includes the bundles with
  `in_panel=dock`, so Confirm all / Confirm, Reject all and Leave out keep their plain
  `action` (the proposal or bundle page) and add `hx-post` to `/ai/panel/bundles/<pk>/`
  (`ChatDockBundle`) or `/ai/panel/proposals/<pk>/` (`ChatDockProposal`), subclasses of the
  owned `ProposalBundleDetail`/`ProposalDetail` (GET and non-htmx POSTs are those pages).
  They decide through the same `proposals.confirm`/`confirm_bundle`/`reject`/`reject_bundle`
  and answer with the panel's chat plus a notice or error (`decided`): a confirm sets
  `HX-Refresh: true` and leaves its "Done" message for the reload, so the page behind
  shows the new row and dock.js reopens the panel (on wide screens; a phone's sheet stays
  closed so the page shows); a reject swaps the panel only. A pending delete's card in the
  panel is only a "Review the delete" link to its own page, and `ChatDockProposal` refuses to
  confirm a delete; Tweak is a link to the full tweak page. Assistant item count:
  `assistant` also sets `assistant_waiting` (None with AI off, else
  `proposals.waiting(user)` (pending, not past `EXPIRY_DAYS`) plus `suggestions.pending`
  counts: two count queries) on every page, chat pages included; base.html renders
  `ai/partials/waiting_count.html` in the Assistant nav item (`#assistant-waiting`, a pill
  with a visually hidden "(N waiting)", empty at zero; one nav serves the sidebar and the
  bottom bar), and a panel decision swaps it out of band (`hx-swap-oob`). Tests:
  `apps/ai/tests/test_panel.py`, `apps/ai/tests/test_panel_proposals.py`,
  `tests/test_cross_user_access.py` (`ai_panel_turn`, `ai_panel_proposal`, `ai_panel_bundle`
  cases, htmx posts from another user, a planted session id).
- **Ask buttons and follow-ups:** `{% ask "question" "Label" %}` (`ai/templatetags/ask.py`, nothing
  with AI off or without the panel) opens the panel and sends at once (`data-ask`,
  `window.copiaAskFrom` in chat.js; without JS a link to the Assistant page). `{% ask_about %}` puts
  the page's `toolsets.PAGE_QUESTIONS` on Trends, Net worth, Runway, Bills, Budgets and Goals;
  `Card.question` and `BudgetRow.why` are the insight cards' and over-budget rows'. Under the last
  answer `toolsets.follow_ups(tools, asked)` offers up to three fixed questions, none while a
  proposal waits. Questions hold at most a category's name. A saved
  chat's page is headed by its title, opens at the latest question, and shows the investing
  disclaimer under the messages (a new chat shows it above).
- **Set up with AI:** `ai/setup.py`, page `/ai/chat/setup/` (`SetupPage`, under the Chat tab,
  so no assistant panel), `/ai/chat/setup/start/` (POST, AI on: `setup.start` creates
  request.user's one `Conversation` of kind setup, title "Set up with AI", and opens the first
  topic not settled) and `/ai/chat/setup/topic/` (POST `action` next | skip | open with `topic`:
  `setup.move`, refused while a PendingTurn waits in it). No id in any URL: the chat is found by
  owner (`conversation_for`). `TOPICS` in order: accounts (manual_accounts), income (plan,
  plan_items), bills (plan, subscriptions, plan_items), budgets (budgets), goals (goals), trips
  (trips; filled by any trip, a user with none presses Skip), school
  (terms, registered; filled only with term mode on and a term, so a non-student presses
  Skip), room (registered; applies only with an active TFSA, FHSA or RRSP account). Each has
  `have(user)` (counts in words from the user's own rows; filled when non-empty), a prompt
  line, and two app-written openers (nothing yet / "You have {have}…"). Opening a topic saves
  its opener as an assistant `ChatMessage` (no AI call, 0 tokens) and sets `since` to its time;
  Next marks the topic done, Skip skipped, and both open the next unsettled topic (wrapping
  round), or `FINISHED` when none is left (topic None). Status per topic: current, done (Next
  or filled), skipped, todo. A question goes through the same `chat.ask`: `setup.current_topic`
  swaps the system prompt for `chat.SETUP_PROMPT` (SYSTEM_PROMPT without the tighten, runway,
  what-if and averages rules, `SETUP_LEFT_OUT`) plus `setup.prompt_addition(topic)`, the
  topic's toolsets go first in `toolsets.candidates(topic=…)` (kept in the turn's `pick` for
  `use_tools` re-picks), and history, earlier toolsets and the 100-message cap count only
  messages since `since`. Confirms with `back=chat` return to `/ai/chat/setup/` (the setup
  chat's `get_absolute_url`). The setup chat is left out of the chat list, the panel's session
  chat, and `/ai/chat/<pk>/` (404). The checklist's optional `setup_chat` step and Settings'
  Getting started group link there; the step is done when `setup.finished(user)`. Tests:
  `apps/ai/tests/test_setup.py` (incl. each topic's first toolset fitting the richest profile,
  and all of them fitting a beginner's).
- **Leak tests:** `tests/leak/test_leaks.py` imports salted fake statements (the CSVs in
  `tests/leak/fixtures/`, the import tests' fixtures and a PDF drawn by
  `apps/imports/tests/pdfs.py`, header with name, address, account number, email, phone and
  SIN) and syncs salted Plaid payloads (`tests/leak/statements.py`, through `fake_plaid`), then
  checks every `prompt_data` builder's output, and the bytes each provider SDK would send
  through `gateway.call` (a mock httpx transport under the real SDKs, all three providers),
  for any scanner kind or any planted name or street (`CANARIES`). It also checks the inputs
  really carry every scanner kind, that raw text sent anyway is blocked with nothing on the
  wire, and that an echoed identifier is redacted in the call log. Coverage guards: every
  public function in `prompt_data` needs a `BUILDER_CASES` entry, and every function under
  `apps/` that calls `ai.gateway.call` (found from the syntax tree, any import style) needs a
  `GATEWAY_CALLER_CASES` entry (`(user, wire)`) that runs it against the planted data (today: the
  suggestions' `_categorize` and `_names` over every planted row, `checkins.write_prose` (the check-ins'
  `ai_text` for four planted weeks with every kind of card, and the summaries' `ai_text` for
  every planted month; tests check that the cards' texts and the summaries' names carry what
  the prompts leave out), and the chat's `_converse`
  with a scripted round calling every tool over every planted span; the `wire` answers
  `script` items as text or tool calls with realistic opaque IDs, which the harness leaves out
  as the gateway does; a test checks processor handles never reach the wire, another runs the
  chat turn on all three providers, another that a flagged question is blocked and stored
  nowhere). A chat message
  the scanner flags is blocked, not redacted. The approved allowed and never lists
  (decisions.md, "AI data rules wording") live in `apps/ai/data_rules.py` and are shown word for
  word on the AI settings page; `apps/ai/tests/test_views.py` checks both match decisions.md.
- **AI settings and keys:** `/ai/` (Settings, Assistant). `connections.overview(user)` works out
  what the page says from `routing.pick`: saved keys, the one in use first, each with what it runs
  and "Switch to ..." (`ai_use`, `use_provider`: turns the AI on, and reads the key's model list when
  it was saved before that was kept); a button to add each other provider; the models line with any picks; and "When a daily
  limit runs out" (`views._fallback_context`: which provider carries on, or the key that would let
  one, and a Fallback badge naming who answered when today's latest ok call was a fallback). The lists
  and the no-training rule are in `ai/partials/what_ai_sees.html`. `/ai/keys/new/` is `KeyConnect`
  with `ConnectForm`: a dropdown of the providers without a key yet, the key, and Cloudflare's
  account ID, shown only for Cloudflare by `static/js/ai_connect.js` and required there by the
  form; every setup guide from `templates/ai/partials/guide_<provider>.html`, one shown at a
  time; "Connect and use it" or "Connect, keep using ..."; `/ai/keys/new/<provider>/` opens it with
  that provider picked, or the saved key's Replace page. `/ai/models/` is the Advanced page: a model
  per task, Automatic by default (naming what that is now), and "Use the best model for everything".
  The activity page adds "(Cloudflare Workers AI, Groq's daily limit ran out)" to fallback rows.
  `ai.services`: `connect_key`/`replace_key` call `keycheck.validate(provider, key, account_id)` first
  (a rejected or unchecked key is never stored; the old key stays on a failed replace) and keep the
  app's models it lists, `delete_key` drops that provider's task picks and turns AI off when it was
  the default provider, `set_enabled(True)` needs a working key for the default provider (a first
  key makes its provider the default), `set_task_models` takes only working keys' models.
  `settings_for(user)` returns unsaved defaults when there's no row. New keys use `ConnectForm`,
  replaced keys `KeyForm` (password inputs, never echoed).
  Providers: Groq, Cloudflare and OpenCode Go through `providers/openai_compatible.py` (Go at
  `https://opencode.ai/inference/go/openai/v1`, with User-Agent `copia/1.0` and an
  `x-opencode-session` from `gateway.session_id`: a UUID5 of the key's row ID and the task),
  Anthropic through `providers/anthropic_messages.py`; Go keys are checked on
  `/inference/go/v1/models` (401 or 403 is a refused key). Tests: `apps/ai/tests/` (the
  `fake_keycheck` fixture stands in for `keycheck.validate`; the root conftest makes
  `keycheck._get` raise).
- **AI proposals:** read tools return Python-computed aggregates. The propose tools are kinds in
  `apps/ai/kinds/` (`KINDS`: `add_income_period`, `add_recurring_expense`, `update_plan_item`,
  `end_plan_item`, `add_detected_expense` in `planning.py`, `set_category_budget` in
  `budgets.py`, `add_goal`, `update_goal` (a goal's or a sinking fund's ref), `add_fund` in
  `goals.py`, `add_term`, `update_term`, `set_term_mode` in `terms.py`, `set_tuition_year`,
  `set_contribution_room`, `set_fhsa_details` in `registered.py`, `add_account`,
  `update_account`, `end_account`, `set_account_balance` in `banking.py`, `add_category`,
  `update_category`, `end_category` in `categories.py`, `add_transaction` (never a
  Plaid-linked account; `usual_account` when none is named), `set_transaction_category`,
  `set_merchant_label` in `transactions.py`, `add_trip`, `update_trip`,
  `set_transaction_one_off` in `trips.py`; `base.py` has `Kind`, the schemas and parsers; strict schemas, money as text like "795.00", categories by the
  user's own expense category name, rows by `ref`); `apps/ai/proposals.py` has the lifecycle
  (a later proposal about the same thing closes the earlier one and Keep both opens it again;
  `what_became` tells the model where each one in the chat stands, never with a name). A
  kind's name starts with its verb (`VERBS`: add, set, update, end, delete; stored as
  `AIProposal.verb`), it lists the models its `apply` `writes`, and `_check_written` rolls a
  confirm back when anything else, or anything on `kinds.NEVER_AVAILABLE`, was written. Its
  `check_values(values, today)` and `check_draft(obj, earlier, today)` hold the chat-turn checks
  (dates already over, the same budget or goal twice). Refs (`apps/ai/refs.py`): `ref(obj)` is a
  prefix (inc, exp, goal, fund, cat, term, trip, acct, txn, bud) and 8 letters from `crypto.blind_index` of
  owner and id (purpose `ai.ref.<prefix>`); `find(user, type, value, rows=None)` and
  `find_many(user, type, values)` match only the user's own rows of that type (active goals,
  funds and categories; active manual accounts only: a Plaid account has no ref), hashing only
  the candidates' ids; a detected recurring charge isn't a
  row, so `detected_ref(user, merchant_key)` ("det-") hashes owner and merchant key and
  `find_detected` matches it among `planning.recurring.audit`'s candidates. Read tools hand them out:
  `get_goals_and_funds` (goals and funds), `get_accounts` (manual accounts, and a
  `not_in_net_worth` list of active accounts left out of it; never a name), `find_transactions`
  (every row, plus `person_transfer` on e-transfers and other person-to-person rows),
  `get_plan_items` (`prompt_data.plan_items`: income and recurring
  expenses not yet ended, at most 40 each, with label (null when `scanner.scan_text` flags it),
  kind, amount, basis, frequency, monthly equivalent, dates, status, category and subscription
  flag, never a typed merchant, plus ended and not-shown counts; the leak tests allow exactly
  the planted plan labels, `PLAN_LABELS`, for this builder and on the wire) and `get_categories` (`prompt_data.categories`: active
  categories in tree order with ref, name, kind and parent, at most 100). `add_goal` (name, target_amount, target_date, optional
  start_date and starting_amount; no account, which Tweak's GoalForm can link) checks the
  name with `scanner.scan_text` like chat text; `update_goal` (ref, new target_amount
  and/or target_date) resolves the ref with `refs.find`, stores the goal by id, and its
  tweak form is `ai.forms.GoalChangeForm`. A goal's name is in the user's summary only: the
  model gets `Kind.model_summary` (`Draft.model_summary`, "Change goal goal-…"), and goal
  previews (target, date, saved, per month and week, now vs new) carry no names. In a chat
  turn a target date already past is refused with its next date, and one goal is changed
  once per bundle. The planning kinds: `update_plan_item` (an income's or expense's ref; amount,
  frequency, basis for income, category for expenses, start_date, or `from_date`: then the
  item ends the day before its next payment on or after that date (from_date itself when the
  frequency changes) and a copy with the change, source ai, starts then; one-offs can't split)
  and `end_plan_item` (ref, end_date; not for one-offs; the preview counts the payments
  dropped in the year after) build a fresh copy of the row each time (`build` runs at draft,
  check and apply) and change one item once per bundle; `add_detected_expense` (det ref,
  optional is_subscription) re-finds the candidate and applies `confirm_detected`;
  `add_term` (kind, name scanner-checked like a goal's, dates, optional pay, pay_basis,
  pay_frequency, rent, a school term's tuition) previews the template's unsaved items and
  applies `create_term_from_template`; `update_term` (term mode on; name, dates) never tells the
  model the stored name; `set_term_mode`, `set_tuition_year` and `set_contribution_room` (a
  negative room allowed, the note never written or shown) create or update by year (and type),
  `set_fhsa_details` keeps whichever detail isn't given. The money-side kinds: `add_account`
  (name scanner-checked, type, currency, optional opening balance and date; never last 4,
  institution or notes; the model's summary has no name) applies `create_account`;
  `update_account` (name, type, include_in_net_worth), `end_account` (archive) and
  `set_account_balance` (signed, today or earlier on a chat turn; replaces that day's) take an
  "acct-" ref, and their previews and model summaries never name the stored account;
  `add_category` (name, kind, optional `parent_ref`), `update_category` (rename) and
  `end_category` (archive; categories are never deleted by the AI) go through the category
  services; `set_transaction_category` (1 to 50 "txn-" refs, a category of any kind by name,
  optional `include_similar`) applies `recategorize` to each row (source user, teaches the
  merchant rule) and, with include_similar, the page's "Apply to others" (source learned, never
  over the user's own picks); it changes only categories, so synced rows' amounts and dates
  stay; `set_merchant_label` (a person-to-person row's ref, a label checked by `clean_label`
  and the scanner) applies `set_label` (creates or renames the person's label); previews list
  rows with the merchant as find_transactions sends it. Trips (`kinds/trips.py`): `add_trip`
  (name scanner-checked like a term's, first and last day, past or coming, at most 90 days by
  the model's own validation) applies `create_trip`; `update_trip` ("trip-" ref; name, dates)
  `update_trip`; both previews show the days and what the trip's dates leave out of forecasts
  (`OneOffs.for_user(..., trips=)` with the unsaved trip, "(now $X)" for a change), a note when
  it overlaps another trip; the model's summaries name the trip by ref (get_trips gives its
  name); Tweak is `TripForm`.
  `set_transaction_one_off` (1 to 50 "txn-" refs of expenses with money out, `one_off`
  yes/no/auto) applies `services.set_one_off` to each (only that field changes); its preview
  lists rows with their status now ("one-off (trip)", "never one-off (your choice)"; the reason's
  short word, never a trip's name); Tweak is `ai.forms.OneOffProposalForm`. `add_fund` (name, target, date,
  optional frequency and starting amount) is a sinking fund through `create_fund`. Archive
  tweak forms pick another account or category. Plain tweak forms live in `ai/forms.py`
  (`ProposalForm.model_data`). `proposals.plan_objects` feeds `effect` each object's
  `plan_changes` (a split's two rows, a term's items) and drops what the plan doesn't count
  (terms, settings, room, tuition), so those have no savings effect. `draft` parses the call (Decimal, dates, the category), builds the unsaved object and
  runs its `full_clean`; any problem goes back to the model as `{"error"}` (an unknown
  category lists the user's expense categories), never filled in by guessing. A valid call is
  a draft whose summary and preview (each payment, frequency, dates, total and payments by month
  for up to 12 months; a budget's old and new amount and what it saves) are computed in Python
  and sent back as the tool result, so its numbers count as the app's. What a budget saves
  (`planning.budget_savings.budget_savings(user, category, amount, period, today)`): the
  category's (and its subcategories') average net spending over runway's full months
  (`runway.spending`: the last 3 the transactions cover, CAD), one-offs left out (the
  category's share of `spending.one_offs`), against the budget as an average month (weekly and
  daily at 365/12 days); `set_category_budget`'s preview adds "Recent spending" ("$520.00 a month
  (average, Jul to Sep 2026, one-offs left out)" or "No full month of spending yet") and
  "Saves" ("$220.00 a month, $2,640.00 a year", or "Nothing: ..." when the budget isn't lower),
  with notes for the one-offs left out (by count, never a trip's name) and the average month,
  and one saying the plan effect is against the plan. A chat turn's day reaches it through
  `Kind.preview_on(obj, today)` (other kinds ignore the day); a saved proposal's review uses
  today. Drafts are saved as pending `AIProposal`s
  with the answer (a failed turn saves none). Pending ones are re-checked against today's data
  wherever they're shown (`present`: fresh preview, or `problem` with Confirm hidden) and expire
  after 7 days (`expire_stale`, run when proposals are shown or confirmed). `confirm` locks the
  row, re-validates and applies it through the app services in one transaction as
  `Actor.ai(user, proposal)` (income and expenses get source ai; a budget is created or its
  amount, period and start changed), then records the user's confirm (an audited update with
  `applied`). `reject` and `tweak` are audited user updates; tweak uses the app's own form
  (IncomePeriodForm, RecurringExpenseForm, `ai.forms.BudgetProposalForm` without the category)
  and keeps it pending. Pages: under each chat answer (Confirm/Tweak/Reject, back to the chat;
  in the assistant panel by htmx, see "Assistant panel"),
  `/ai/proposals/` (pending, then the last 50 decided), `/ai/proposals/<pk>/` (review, POST
  `decision=confirm|reject`) and `/ai/proposals/<pk>/tweak/`. No tool moves money. All math
  is in Python.
  Deletes (`ai/kinds/deletes.py`): `delete_item(ref)` deletes one row named by its ref, the
  prefix picking the type (`inc-`/`exp-` from get_plan_items, `bud-` from get_budgets, new
  `refs` type "budget", `goal-`/`fund-` from get_goals_and_funds, `term-` from get_terms,
  `trip-` from get_trips (`delete_trip`: its expenses go back to the automatic rule), `txn-`
  from find_transactions, manual rows only); `acct-`/`cat-` refs are refused with a pointer
  to end_account/end_category (archive only). `delete_merchant_label(ref)` takes a person's
  transaction ref; `delete_room_or_tuition(entry, year)` entered TFSA/FHSA/RRSP room or a
  year's tuition. Each writes through the app's delete service (`delete_income`,
  `delete_expense`, `delete_budget` (its rollover entries cascade), `delete_fund` (its
  adjustments, each audited), `delete_term` (items unlinked), `delete_transaction` (a transfer's
  other half unlinked), `delete_label` (rows renamed back), `delete_room`, `delete_tuition`).
  Previews say what goes with the row and what stays (past payments, rollover history,
  adjustments, linked items, the transfer half, rows renamed back) and, for plan rows, the
  plan's change without it: `plan.compare` and `funds.Book` leave out a change marked
  `removed`. No name the AI mustn't see is in a delete's preview or model summary. The stored
  row is not re-validated (nothing about it changes); Tweak is refused ("nothing to tweak").
  `AIProposal.is_delete` (verb delete): cards in red (`.proposal.delete`, a Delete badge,
  "Confirm delete" / "Don't delete", no Tweak); `confirm_bundle` leaves deletes out (only
  deletes waiting: "Confirm each delete on its own"), the bundle's stored and live effect and
  `bundle_result`'s effect leave them out (with a note), `present_bundle` sets `waiting` (all)
  and `pending` (what Confirm all applies); a confirmed delete keeps the summary and preview it
  was confirmed with (worked out before the row goes).
  Bundles: the proposals from one chat answer are one `ProposalBundle` (`save` makes it).
  `draft(..., earlier, today)` refuses a second budget for the same category in a bundle and,
  in a chat turn, income or an expense already over before today, naming the dates a year on.
  After each propose call the model also gets `bundle_result`: the bundle's summaries and its
  `effect` so far. `effect` runs `planning.plan.compare` (the monthly plan with the unsaved
  objects added or, for an edited budget, swapped in by pk, so gross pay is taxed with the rest
  of its year) over 12 months from this month (or from the first change past that window):
  average projected left over now and with the changes, the change a month and over 12 months,
  and each month that changes. Pages show it above the items (`present_bundle`: live from
  today's data for the pending ones that can be applied while any wait, else the stored one).
  Confirm all (`confirm_bundle`) checks every pending proposal, then applies them in one
  transaction (any failure rolls all back, naming the one); Reject all; each item keeps Tweak
  and, while others wait, Leave out (reject). The proposal list shows bundles.
  Tightening (`budgets/tighten.py`, `prompt_data.week_tightening`): per top-level expense
  category, the usual week is the average of the 8 full weeks before this one; the cap is the
  usual week or the week's budget, whichever is lower, less 20%, rounded down to $5, never below
  what's spent; left per day spreads the rest over the days left (today included). Categories
  holding a recurring expense active today are fixed costs and left out, as is uncategorized
  spending; at most 8, biggest saving first, with the total and what it comes to a month.
  Tests: `apps/ai/tests/test_proposals.py` (with the guard tests),
  `test_proposal_views.py`, `test_refs.py` (refs, get_plan_items, get_categories),
  `test_planning_proposals.py` (the planning, term and registered kinds),
  `test_money_side_proposals.py` (accounts, categories, transactions, labels, funds),
  `test_delete_proposals.py` (the delete kinds, bundles and red cards); the leak test's chat
  round calls every propose tool, good calls and failing ones, and a second turn every delete.
  AI eval (`apps/ai/evals/`): `cases.json` holds a fixed `today` (2026-10-25) and 52 cases
  (every propose tool has at least one, a test checks; besides the list below: the five trip
  and one-off cases, a detected charge added by its "det-" ref, deleting an e-transfer label,
  archiving a credit card and a category, renaming an account, pushing a goal's date, a term's
  new end date with term mode on; and 10 scripted setup cases, one or two per topic, below).
  The earlier chat messages (a savings goal, `add_goal`, is the 11th; a goal's or term's `name` is scored by
  `label_words` like a label) (co-op plus rent, written out and in shorthand; net biweekly part-time pay; a
  phone plan; one-off tuition; a one-off gross bonus; a weekly budget; two budgets at once;
  "$300 a month on eating out" and what it saves (Dining rows with a marked one-off; its
  `answer_quotes: ["Saves"]` makes the answer state the preview's Saves amount);
  rent going up from January and quitting a job (each with its own `rows`); a year's
  tuition; TFSA room; FHSA details; term mode on; a school term with rent and tuition; a
  savings account with a balance; a credit card's balance; a subcategory; renaming a category;
  recategorizing a merchant's rows; labelling an e-transfer person; a yearly sinking fund;
  deletes: the rent expense and the car goal in one ask, a gym membership, the Dining budget, a
  manual transaction and TFSA room; and one that must propose nothing: a job with no pay
  given).
  A case's `rows` (income, expenses, accounts, categories, transactions, funds, budgets (named by
  their category) or contribution room; a field
  "@<name>" is an earlier row or one of the user's categories) are added for the user only
  while it runs (`evals.seeded`, deleted after, also around the offline check) and "@<name>"
  in an expected `ref` or `*_ref` becomes that row's ref (in `refs`, every row of that name);
  a draft's `ref` is scored by the row it names, `refs` by its transactions in any order and
  `<field>_ref` by the row in that field,
  each with `expect` (`propose` or `none`) and expected calls: `arguments` (one right answer),
  `label_words`, `accept` (a list of values or a `{from, to}` range), `ignore` and `absent`.
  `evals.score(case, drafts, answer)` pairs drafts with expected calls of the same tool (the
  pairing with most fields right), compares parsed values (Decimal, dates, category names
  ignoring case) and lists each problem ("asked instead of proposing: …", "missing: …",
  "extra: …", "<tool> <field>: expected …, got …", and with `answer_quotes` "answer doesn't
  quote Saves ($220.00)" unless the answer writes the first amount of that preview row, with
  or without cents and commas). `evals.check_case(user, case, today)` is
  the offline check: schema, `proposals.draft` on `today` for the expected arguments and each
  accepted alternative, rule fields that exist, and the expected answer scoring as a pass.
  A setup case has a `topic` (an `ai.setup` key) and `turns` (user messages; a turn with
  `"expect": "none"` must propose nothing, as its message lacks what a good reply asks for:
  "I've got two accounts.", then the accounts with balances). `evals.run(user, case, today)`
  runs each turn through `chat.dry_run(..., script=)` with a `chat.Script` standing in for the
  saved chat (the topic, its opener and every earlier question and answer as history, toolsets
  used earlier), scores every turn's drafts together and returns `Run` (drafts, each turn's
  drafts, last answer, errors, tokens, calls, seconds waited and waits, counting the gateway's
  waits inside a request too). Rows may also be a `label` (from the person's
  `raw_description`) or `settings` (e.g. `term_mode`, put back after), and "@det:<merchant>"
  is the detected charge's ref. `Score.by_tool` tallies each expected tool's proposals made and
  fields right. `proposals.draft` makes a draft on the turn's `today`
  (`kinds.base.drafting_on`/`draft_day`), so add_detected_expense finds the charges
  get_subscriptions listed that day.
  `chat.dry_run(user, text, today)` runs a question as a new chat's first turn exactly as
  `ask` does (prompt, profile, tools, 200s per request) but saves nothing (no chat, proposal,
  PendingTurn or cached profile) and sleeps through a wait `ask` would keep pending (up to
  `MAX_TURN_WAIT`), returning `DryRun(answer, drafts, tools_used, errors, tokens, rounds,
  waited, unverified)`. `manage.py ai_eval --provider --model --email [--case id ...]
  [--skip-model-check]` refuses unless DEBUG, needs that user to have AI on and a working key
  for the provider, checks the model ID against the provider's live list (`keycheck.
  list_models`), runs each case inside `model_override` and prints a line per case (PASS/FAIL/
  ERROR, turns, proposals, calls, tokens, seconds, waits), its problems, tool calls that came
  back as errors and numbers not from the app, then a "By tool" table (cases passed,
  proposals made and fields right per propose tool), the setup cases passed, the score (cases
  and pass rate, proposals made, fields right, asked or explained when it should), the tokens
  used (and per call) and the seconds waited for rate limits over how many waits. A wait past
  `MAX_TURN_WAIT` (a daily limit: `chat.LimitReached`, with `resume_at`) stops the run and
  prints the `--case` list of the cases left, instead of failing each of them. Calls are logged and count against
  the user's monthly tokens. Tests: `apps/ai/tests/test_eval.py` (in the normal run; the live
  eval is the command itself).
  AI category and merchant-name suggestions follow the same rule: they apply only when the user
  accepts them, on the import review or one at a time or all at once for saved rows.
- **Settings and secrets:** `config/settings/{base,local,production,test}.py`, with values only
  from the environment. `base.py` reads `.env` if present (real environment variables win) and
  requires `DJANGO_SECRET_KEY`, `FIELD_ENCRYPTION_KEY`, `BLIND_INDEX_KEY` and `DATABASE_URL`; `production.py` forces
  DEBUG off, requires `DJANGO_ALLOWED_HOSTS`, `APP_BASE_URL` (also the only CSRF trusted origin),
  `EMAIL_URL` and `DEFAULT_FROM_EMAIL`, and sets HTTPS redirect (trusting `X-Forwarded-Proto`),
  secure + HttpOnly cookies, HSTS one year with subdomains and preload; `test.py` sets a throwaway
  secret, Fernet key, blind-index key and in-memory SQLite, and installs `tests.testapp`, so tests
  need no keys. `tests/test_production_settings.py`
  runs `check --deploy --fail-level WARNING` with production settings. `config/wsgi.py` defaults to production settings, `manage.py` to local. Email uses Django
  6.1's `MAILERS` setting (console locally, SMTP built from `EMAIL_URL` in production;
  `EMAIL_BACKEND` is deprecated). Dev-only Plaid and LLM keys in `.env` are read only by
  `scripts/preflight.sh` and `manage.py seed_dev_credentials --email <dev user>` (refuses to run
  unless DEBUG), which stores each provider whose variables are set as that user's own encrypted
  keys through `plaid_sync.services` and `ai.services`, so the provider checks them first. The AI
  eval (DEBUG only) runs through the gateway as that user. `tests/test_no_global_keys.py` fails if
  any other file under `apps/` or `config/` (tests aside) names `PLAID_*`, `GROQ_API_KEY`,
  `CLOUDFLARE_*`, `ANTHROPIC_API_KEY/AUTH_TOKEN/BASE_URL` or `OPENAI_API_KEY/BASE_URL/ORG_ID/
  PROJECT_ID` (the SDKs' fallbacks), or if any module under `apps/` but that command reads the
  environment at all.
- **Demo data** (`manage.py seed_demo [--reset] [--hold-back-samples] [--samples DIR]`, DEBUG
  and a local database only: `demo.guard.database_problem` refuses without DEBUG, on Vercel, or
  when the database isn't SQLite or a Postgres on localhost, and `capture.py --prepare` runs
  the same check before it writes anything; `apps/core/demo/`, tests `apps/core/tests/test_seed_demo.py`): creates
  `demo@example.com` (password `copia-demo-2026`, email verified) for the showcase captures.
  `statements.Story(today)` is Alex, a Waterloo co-op student: the four-month block holding today
  is a school term, the block before it a co-op term in Toronto, the history starts two months
  into the school term before that and ends yesterday. A seeded random walk in Decimal cents
  gives the same rows for the same day: a BMO chequing account (pay, rent, phone, the card
  payment, tuition and OSAP, savings transfers), a CIBC Visa (everyday spending), Wealthsimple
  Cash (savings, interest), a BMO US dollar account (a New York trip) and a Wealthsimple TFSA
  (contributions, buys, dividends; holdings snapshots at each month end). Each month's files are
  rendered as the banks export them (BMO and CIBC CSV, Wealthsimple CSV) and `seed.seed` runs
  them through `imports.create_batch` and `confirm_group` as one review per month, leaving
  duplicates unticked and picking Alex's category where the suggestion differs (which teaches
  the merchant rules); the landlord's e-transfer is labelled Rent. The current month's files
  start 3 days before the 1st (so a few rows show as already imported); for chequing, the Visa
  and Wealthsimple Cash (a PDF) they're written to `scripts/showcase/samples/` (gitignored) for
  the import video, and `--hold-back-samples` leaves them unimported. Everything else goes
  through the app services: balances and manual holdings, budgets (daily, weekly, monthly; the
  rollover runs' start backdated with `core.services.update`, then `rollover.settle`), three
  sinking funds with adjustments, an emergency-fund goal on Wealthsimple Cash, terms, co-op, TA
  and OSAP income, bills, the trip, tuition, TFSA and RRSP room, term mode on and the checklist
  dismissed. Without `--reset` an existing demo user is left alone; `--reset` deletes it through
  `users.deletion.delete_account`. No other user is read or written.
- **Showcase screenshots** (`scripts/showcase/capture.py`, DEBUG dev server only; Python
  Playwright pinned in requirements-dev.txt, driving the preinstalled Chromium in
  `/opt/pw-browsers`, through the agent proxy when `HTTPS_PROXY` is set so Plaid's CDN loads):
  `--prepare [--reset]` (re)creates the demo user with `seed_demo`, stores the dev keys on it with
  `seed_dev_credentials` and turns AI on; a plain run signs in as demo@example.com and saves 22
  PNGs at 1440 wide and deviceScaleFactor 2 to `scripts/showcase/out/` (gitignored) with
  `manifest.json` and `manifest.md` (file, page, theme, caption), `--only` for some (name, slug or
  feature), `--copy-to DIR`. Month-level charts use last month (`?month=`); dark shots emulate
  `prefers-color-scheme` before loading, since the charts read the theme as they draw; Chart.js
  animation is turned off by an init script; a full-page shot widens the window to the page
  height (the sticky sidebar breaks stitched screenshots); pages with per-seed IDs (a CIBC import,
  the TFSA) are reached by clicking. The AI shots delete the demo's old chats, ask a spending
  question and a co-op job proposal on the real provider, and reject the proposal afterwards; the
  browser skips `/ai/suggestions/run/` so a waiting-count badge doesn't appear in every shot. The
  Plaid shots run last: Link's institution picker in Sandbox, then a real link to Tartan-Dominion
  (user_good) and Bank connections; since its test accounts then show everywhere, the script
  refuses any non-Plaid shot while a bank is linked (`--prepare --reset` first). Every shot first
  goes through `privacy.check_page`: the visible text of every frame for the values of the dev-key
  variables (`privacy.SECRET_VARIABLES`, any 10-character slice), emails other than
  demo@example.com and digit runs of 7+, and the HTML for keys and emails; a hit refuses the save
  and exits 2, naming the variable, never its value. A visible flash or loading indicator fails
  the shot (after one reload). Tests: `tests/test_showcase.py`.
- **Showcase videos** (`scripts/showcase/record.py` drives the browser, `video.py` holds the pure
  parts; DEBUG dev server only): records the spec's five user stories (start-of-term,
  can-i-spend-this, wheres-my-money, got-a-co-op-job, linking-a-bank) plus `dashboard-loop`, a
  silent ~9 s scroll down last month's dashboard and back for the page's hero, each in its own
  Playwright context at 1280x800 (signed in through a separate context's `storage_state`, so the
  login page isn't recorded), `--only` for some. Frames come from CDP's `Page.startScreencast`
  (`record.Screencast`: a JPEG at quality 92 each time the page repaints, up to 60 a second, saved
  with its timestamp), joined by an ffmpeg concat script (`video.concat_list`: each frame shown
  until the next). It resets the demo
  itself: `seed_demo --reset --hold-back-samples` before the import story (which uploads the
  three files in `scripts/showcase/samples/` live), `capture.prepare(reset=True)` before the next
  story after one that changed the demo (import, confirmed proposal, Plaid link;
  `video.resets_before`), and once more at the end, so the demo is left fresh with no bank
  linked. An init script (`record.OVERLAY`, every frame including Plaid Link's) draws a cursor dot
  that follows Playwright's real mouse events, a ripple on each press and, in the top frame, a
  caption band across the bottom (styled through `element.style`, which the CSP allows; text and
  cursor kept across navigations in sessionStorage; body padded so nothing hides behind it), and
  removes flash messages (`ul.messages[role=status]`; the reconnect banner stays). `Director`
  moves the mouse in eased steps, types at 45 ms a key, scrolls with an eased rAF animation, and
  at every pause runs `privacy.check_page` on all frames plus the problem check (flash, loading,
  error); a hit throws the recording away (exit 2). A `video.Timeline` keeps segments of raw time:
  waits (the AI's answer, "Opening Plaid Link…" and Link's spinners, the offscreen Sandbox sync,
  the empty review after confirming an import) are cut. No story shows an error or a failed
  state (the Plaid story ends on the linked accounts, not on a provoked reconnect); every video
  is checked at 2 fps before it's kept. The co-op story retakes (up to 3, rejecting the proposal
  and resetting the demo first, so the change log shows only the kept take) when the chat flags
  a number the AI didn't get from the app. ffmpeg resamples to 25 fps, trims and
  concatenates the segments with a 0.4 s fade from and to white (none on the loop), encodes H.264 yuv420p,
  `+faststart`, no audio, starting at CRF 20 (23 for the loop) and raising it by 2 until the file
  is under 5 MB (2 MB for the loop), then takes a poster JPEG at the story's `poster` mark. Output
  goes to `scripts/showcase/out/videos/` (gitignored) with `manifest.json` (slug, file, poster,
  title, 2-3 sentence description, loop, duration, size, CRF) and `manifest.md`; `--copy-to DIR`,
  `--keep-raw` keeps the frames and concat scripts in `out/videos/raw/`. The co-op story confirms the AI's proposal on camera
  (the final reset removes it). Tests: `tests/test_showcase_video.py`.
- **Deploy:** Vercel deploys the `production` branch only (`git.deploymentEnabled` in
  vercel.json turns off every other branch, so merging a task into main deploys nothing). /ship
  deploys by fast-forwarding `production` to main (`git push origin main:production`). The
  build installs `pyproject.toml`'s dependencies (the copy of `requirements.txt`), runs collectstatic with production settings (so every
  required variable is set for the build too), then `scripts/vercel_build.py`: on production
  builds (`VERCEL_ENV=production`) only, `migrate --noinput` and `createcachetable` with
  `DATABASE_URL` swapped for `DIRECT_DATABASE_URL`; a failure fails the build, so the old
  deployment keeps serving. The new code goes live only after its migrations, so a migration must
  still work with the code before it (add, backfill, then require; never drop a column in use; a
  new NOT NULL column needs `db_default`, as the old code saves rows without it).
  `production.py` adds the DatabaseCache (`django_cache`) and `sslmode=require` for Postgres
  (a stricter mode in the URL wins). The daily cron is `0 10 * * *` (UTC, about 6am Eastern,
  any time in that hour on Hobby) at `/cron/daily/` exactly (Vercel's cron doesn't follow
  redirects). `tests/test_vercel.py` checks vercel.json against the app and runs the build
  script on a scratch SQLite file; `tests/test_production_settings.py` has the cache, Neon,
  Brevo and CRON_SECRET rejection tests that /ship needs.
  First-time setup (yours, once): (1) Neon: a project in AWS us-east-1; copy the pooled
  (`-pooler`) and direct connection strings. (2) Brevo: a free account, a verified sender
  address, an SMTP key (Settings, SMTP & API). (3) Fresh secrets generated on your machine with
  the commands in `.env.example`, never the dev ones. (4) Vercel: import the GitHub repo, then
  in Settings, Environments, Production, Branch Tracking set the branch to `production`; add
  the variables below for Production (and Preview, if you ever deploy one by hand), with
  `DJANGO_SETTINGS_MODULE=config.settings.production`, `DJANGO_ALLOWED_HOSTS` and
  `APP_BASE_URL` for the project's `*.vercel.app` domain, and `CRON_SECRET` 16+ random
  characters. (5) Create the `production` branch from main to trigger the first deploy, then
  check the build log shows both migration steps and a sign-up email arrives.
- **Testing:** pytest-django (`pyproject.toml` points it at `config.settings.test`; app tests live
  in `apps/<app>/tests/`, e.g. `apps/banking/tests/test_views.py`; the root `conftest.py` has the
  `alice` and `bob` user fixtures). Ruff skips generated migrations. External APIs (Plaid, LLMs, Bank of Canada) are wrapped in thin
  client modules that tests replace with fakes, so no test touches the network except the opt-in
  AI eval. The root `conftest.py` makes `plaid_sync.client._api`, `core.fx._get`, `ai.keycheck._get` and `ai.providers._http_client` raise in every test
  (`valet_down` makes Valet unreachable, `usd_rates({date: rate})` stores rates;
  `apps/core/tests/test_fx.py` answers from a saved real Valet response);
  `apps/plaid_sync/tests/conftest.py` has the `fake_plaid` fixture (stands in for every client
  function: answers for `validate`, per-token errors for `remove_item`, link tokens, exchanges
  and `get_accounts` with `plaid_account()`/`item_info()` data (balances default to None),
  `holdings` for `get_holdings` (`holdings()`, `plaid_holding()`, `plaid_security()`),
  `investment_pages` for `get_investment_transactions` (`investment_page()`,
  `plaid_investment()`), `errors` per step, and records each call; `sync_pages` lists `sync_transactions` answers (pages from `sync_page()` with
  `synced()` rows, or exceptions) in order); client tests parse answers into plaid-python's own
  models (`plaid_response`), and the raw-JSON sync answer is checked against its model too. Fixtures are realistic fake statements and Plaid payloads with no real data.

## External services
<!-- APIs, auth providers, storage, email, etc. -->
- Vercel (Hobby): hosting. Functions get up to 300s, request and response bodies max 4.5 MB
  (stream large responses such as exports), cron is daily only, runs on production deployments
  only and isn't retried.
- Neon (free): Postgres with 0.5 GB storage that scales to zero. The app uses the pooled
  (`-pooler`, PgBouncer transaction mode) URL with `sslmode=require`, `CONN_MAX_AGE=0` and
  `DISABLE_SERVER_SIDE_CURSORS=True`. Migrations use the direct URL.
- Plaid: each user's own keys. Read-only products, Sandbox first. The Trial plan for new US/CA
  developer teams gives real data for up to 10 Items, and removing an Item doesn't free a slot.
- LLM providers, each user's own key: Groq (default, free tier with per-organization rate
  limits), Cloudflare Workers AI (10,000 free neurons/day), Anthropic (optional, paid). Keys are
  checked by listing models (`ai/keycheck.py`, standard library `urllib`, which also lists every
  model for `check_ai_models`). Calls: Groq `https://api.groq.com/openai/v1`, Cloudflare
  `https://api.cloudflare.com/client/v4/accounts/<id>/ai/v1` (both chat completions), Anthropic
  `https://api.anthropic.com` Messages API. OpenCode Go (`https://opencode.ai`, a paid monthly
  plan; limits per 5 hours, week and month, and all three count every call): its page says the plan is
  sized for "typical coding agent traffic", so a budgeting app isn't what it's sold for.
- Bank of Canada Valet API: daily USD/CAD rate (series FXUSDCAD, business days, published
  around 16:30 Eastern, history from 2017-01-03), no key needed; read with the standard
  library's `urllib` from `core.fx`
- Brevo (free, 300 emails/day): production SMTP (verification, password reset, invites) at
  `smtp-relay.brevo.com:587` with STARTTLS, from one verified sender address (no domain needed).
  Dev uses the console backend.
- ngrok (dev only): exposes the local webhook endpoint to Plaid

## Environment variables
<!-- Names and what they're for. Never the values. -->
- `DJANGO_SETTINGS_MODULE`: `config.settings.local` by default, `config.settings.production`
  on Vercel
- `DJANGO_SECRET_KEY`: Django signing key
- `DJANGO_DEBUG`: True only for local development
- `FIELD_ENCRYPTION_KEY`: Fernet key(s), comma-separated; the first encrypts
- `BLIND_INDEX_KEY`: HMAC key for blind indexes, 32+ characters, required everywhere, never rotated
- `DATABASE_URL`: SQLite locally, Neon pooled URL in production
- `DIRECT_DATABASE_URL`: production only, Neon direct URL used by migrations
- `DJANGO_ALLOWED_HOSTS`: production host names
- `APP_BASE_URL`: public base URL for invite links, Plaid webhook URLs, emails and CSRF origins
  (ngrok URL in dev; required in production)
- `CRON_SECRET`: production only (16+ random characters); Vercel sends it as a Bearer token to `/cron/daily/`. When it's
  unset (locally), the endpoint rejects every request
- `EMAIL_URL`, `DEFAULT_FROM_EMAIL`: production SMTP (required there), Brevo's
  `smtp+tls://<login>:<SMTP key>@smtp-relay.brevo.com:587` with the login's `@` written as `%40`;
  the from address must be a sender you verified in Brevo (Senders & IP), written as
  `Copia <you@example.com>`. Never the `<id>.brevosend.com` address: Brevo shows that as the From
  header of mail it sends for a verified Gmail sender, but rejects it as a sender itself
- `DB_CONNECTION_STRING`: cloud-session environment only (the app never reads it): the snippet
  copied from Neon's Connect dialog, kept so the Neon URLs can be found again. The value holds the
  database password, so it is never committed or printed. Vercel's `DATABASE_URL` is its pooled
  form (host contains `-pooler`) and `DIRECT_DATABASE_URL` is the same string without `-pooler`
- `SMTP_SERVER`, `BREVO_PORT`, `BREVO_LOGIN`, `SMTP_KEY`: the Brevo SMTP details, set in the cloud
  session environment only (the app never reads them). Use them to build Vercel's `EMAIL_URL`
  (`smtp+tls://<BREVO_LOGIN with @ as %40>:<SMTP_KEY>@<SMTP_SERVER>:<BREVO_PORT>`).
  `BREVO_API_KEY` (Brevo's API) and `BREVO_MCP_KEY` (its MCP server) are also cloud-session only,
  for Claude's own use; the app sends mail by SMTP and never needs them, so they don't go in Vercel
- `PLAID_ENV`, `PLAID_CLIENT_ID`, `PLAID_SECRET`: dev only, for the preflight check and seeding
  your own Sandbox credentials
- `GROQ_API_KEY`, `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`, `ANTHROPIC_API_KEY`: dev only,
  for preflight checks and `seed_dev_credentials` (your own keys, which `ai_eval --email` then
  uses through the gateway)
- `VERCEL_ENV`: set by Vercel (production, preview or development), so `scripts/vercel_build.py`
  migrates only for production builds
- `VERCEL_URL`: set by Vercel to the running deployment's own hostname; `production.py` adds it to
  `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS`, so that one deployment URL works besides the stable
  domains in `DJANGO_ALLOWED_HOSTS` (no other `*.vercel.app` host is allowed)

## Project skills
<!-- Procedures saved as skills in .claude/skills/. Name and one line each. -->
- `browser-check`: run the dev server, sign in a test user, drive changed pages in Chromium and
  report CSP violations, console errors and page errors (for UI changes in /build step 4);
  error pages are checked on scratch DEBUG-off settings with routes that raise each error;
  covers invite and approval sign-ups and the admin's 2FA code step.
- `add-owned-feature`: build a user-owned data feature (OwnedModel, audited services,
  OwnedModelForm, scoped views with GET confirm pages, cross-user cases, tests, browser check),
  copying `apps/banking/`.
- `write-migration`: migrate a change to an existing model (nullable field, RunPython backfill
  with historical models, a separate migration to make it required, drift check, backfill tried
  on a scratch SQLite DB), copying `apps/imports/migrations/0002-0003`.
- `add-activity-parser`: add a brokerage activity export layout (layout class and type map in
  `apps/imports/parsers/activity.py`, a reader for HTML or `.xlsx` files, fake-data fixture,
  parser/staging/confirm/review tests, browser check), copying the Wealthsimple activity layout.
- `merge-task`: after each task's commit, re-run the gate, merge main in, push, open a PR into
  main and merge it (merge commit), then fast-forward the branch to main and push. Merging
  never deploys: Vercel deploys only `production`.
- `add-proposal-kind`: add a propose tool (a Kind in `apps/ai/kinds/`: parse with refs and
  money as text, Python summary and preview, apply through the audited service, `writes`, Tweak
  form, chat-turn checks, a place in one toolset), with guard, leak and eval coverage and a live
  check, copying `apps/ai/kinds/goals.py`.
- `add-chart`: add a chart (Decimal aggregation in `apps/insights/charts.py`, string-amount
  serializer, read-only `ChartView`, table fallback, `charts.js` component, cross-user exemption,
  tests, browser check), copying the dashboard's three charts.
- `add-plaid-call`: add a Plaid endpoint (client wrapper on the owner's keys returning
  dataclasses, `fake_plaid` stand-in, service mapping Unreachable/PlaidError, tests with
  `plaid_response`, a real Sandbox run on a scratch DB), copying the Link flow in `apps/plaid_sync/`.
- `live-ai-check`: check an AI change against a real provider: seed or reuse `dev@example.com`
  with `seed_dev_credentials`, turn AI on, run `chat.dry_run`, suggestions or `ai_eval`, read
  LLMCallLog (status, tokens, waits) and report.
- `add-chat-tool`: add a read-only chat tool (Decimal module in its app, `prompt_data` builder
  with string amounts and no names, `READ_TOOLS`/`TOOL_LABELS`/`run_tool` entries, one toolset
  in `apps/ai/toolsets.py` with words that pick it, leak-test
  case and call, chat tests, live check), copying `get_runway`.
