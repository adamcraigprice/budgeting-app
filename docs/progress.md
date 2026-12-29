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

## 2026-10-22: Preflight gate and cloud venv setup
Changed: Added scripts/preflight.sh (PASS/FAIL/SKIP, never prints secrets, reads .env or falls back
to environment variables) with 12 tests, .env.example, and scripts/setup_venv.sh run by a new
SessionStart hook plus a CLAUDE.md rule. Pinned pytest 9.1.1 and ruff 0.17.1. Plaid variables are
now PLAID_ENV/PLAID_SECRET in the cloud environment (renamed by you); preflight passes with them.
Files: scripts/preflight.sh, scripts/setup_venv.sh, tests/test_preflight.py, .env.example,
requirements-dev.txt, .claude/settings.json, CLAUDE.md
Next: Project skeleton (Milestone 1 task 2). Remove PLAID_USERNAME, PLAID_USERPASSWORD and
GROQ_CLIENT_ID from the cloud environment if the app doesn't need them.

## 2026-10-23: Project skeleton
Changed: Pinned runtime requirements (Django 6.1.2, django-environ, dj-database-url, WhiteNoise,
django-htmx, psycopg) and pytest-django. Settings split into base/local/production/test, custom
User (UUID, lowercase unique email, no username) in the first migration, base template with htmx
2.0.11, Alpine CSP 3.17.4 and Chart.js 4.5.1 vendored from npm by a new script, pytest + ruff
config in pyproject.toml. Production collectstatic was failing on Chart.js's missing source map,
now vendored and covered by a test. 30 tests pass, preflight's Django checks pass, the home page
loads all three libraries in Chromium with no console errors.
Files: requirements.txt, pyproject.toml, manage.py, config/, apps/users/, apps/core/,
templates/, static/vendor/, scripts/vendor_assets.sh, tests/test_smoke.py
Next: Auth (Milestone 1 task 3): allauth, invites, TOTP, axes on Django 6.1, idle timeout, admin
limited to users and invites, production HTTPS/cookie/HSTS/CSP settings.

## 2026-10-23: Auth
Changed: allauth email login with mandatory verification, invite-only signup (`Invite` stores a
code hash; `/invite/<code>/` opens signup for that session; `create_invite` prints a link), TOTP +
recovery codes with secrets encrypted by a new `core.crypto` (MultiFernet), django-axes 8.3.1
(works on Django 6.1: 5 failures per email + IP, 15-minute lockout) behind allauth's per-IP limit,
30-minute idle timeout, login required by default, Django's CSP everywhere, admin limited to users
and invites behind allauth's login, production HTTPS/cookie/HSTS and SMTP-from-EMAIL_URL settings.
60 tests pass, `check --deploy` passes with no warnings, and Chromium ran invite to signup to
email confirm to TOTP setup to TOTP sign-in plus the admin with no CSP violations.
Files: requirements.txt, config/settings/, config/urls.py, apps/core/crypto.py, apps/users/
(models, adapters, services, views, admin, create_invite), templates/, conftest.py, tests
Next: Security foundation (Milestone 1 task 4). Production now requires APP_BASE_URL, EMAIL_URL
and DEFAULT_FROM_EMAIL.

## 2026-10-23: Project skill browser-check
Changed: Added the browser-check project skill (dev server, seeded or invite-signed-up user,
Playwright in Chromium, CSP/console/page-error report, cleanup), with the gotchas from the auth
task's browser run. You approved it after the auth task.
Files: .claude/skills/browser-check/SKILL.md, docs/architecture.md
Next: Security foundation (Milestone 1 task 4).

## 2026-10-23: Security foundation
Changed: `EncryptedTextField` (only `isnull` lookups) and `BlindIndexField` + `crypto.blind_index`
under a new required `BLIND_INDEX_KEY` (settings, preflight, .env.example). `rotate_encryption_keys`
re-encrypts every encrypted field and allauth MFA data. `OwnedModel` with `for_user()`,
`OwnedObjectMixin`, `OwnedModelForm` (scopes related choices), `AuditEvent` (core migration 0001)
and audited `core.services` create/update/delete with `Actor`. `tests/test_cross_user_access.py`
walks every URL: today's are exempt with reasons, and a test-only app proves the checker catches
an unscoped view. 93 pass (1 placeholder skip until the first owned route), ruff clean, preflight
passes with a throwaway key. The DRF mixin waits for the charts task, as agreed.
Files: apps/core/ (crypto, fields, models, audit, services, views, forms, rotate_encryption_keys,
migrations, tests), tests/test_cross_user_access.py, tests/testapp/, config/settings/, scripts/preflight.sh
Next: Manual accounts (Milestone 1 task 5): first real `CASES` entries in the cross-user test.

## 2026-10-23: Manual accounts
Changed: New `apps/banking`: `Account` (name, last 4 and notes encrypted; 10 types with a derived
group; CAD/USD; archived; include in net worth) and `BalanceSnapshot` (one per account per date,
in the account's currency). Audited services create (with optional opening balance), edit,
archive/restore, record a balance (same date replaces) and delete a balance. The currency locks once
balances exist. Pages: list grouped by group with latest balance, add, detail with history and
update-balance form, edit, archive confirm, delete-balance confirm. Free-text fields reject 5+ digit
runs and grouped card numbers. Added `core.money` (Currency, money/currency fields), the `money`
template filter and the first real cross-user `CASES`. 144 tests pass, preflight OK, Chromium checked
every page with no CSP or page errors.
Files: apps/banking/, apps/core/ (money, validators, templatetags/money), templates/banking/,
templates/base.html, tests/test_cross_user_access.py, conftest.py (alice/bob fixtures moved here)
Next: Categories and transactions (Milestone 1 task 6).

## 2026-10-23: Project skill add-owned-feature
Changed: Added the add-owned-feature project skill (app, OwnedModel, migration, services, forms,
scoped views with GET confirm pages, templates, cross-user cases, tests, checks), copying
`apps/banking/` with this task's gotchas. You approved it after the manual accounts task.
Files: .claude/skills/add-owned-feature/SKILL.md, docs/architecture.md
Next: Categories and transactions (Milestone 1 task 6).

## 2026-10-23: Categories and transactions
Changed: New `apps/transactions`: `Category` (kinds, one-level subcategories, palette colour,
archive; 22 defaults copied to every new user by a signal, `seed_default_categories` for older
users), `Transaction` (signed amount, merchant_key, encrypted notes and raw description, kind from
category or sign, transfer pair) and `MerchantRule` (learned on recategorize). Audited services for
category CRUD/archive/delete-with-move, manual transactions, recategorize + apply to others, and
mark/unmark transfers with an optional linked half. Pages: categories list/add/edit/archive/delete;
transactions list with filters, per-currency totals, pagination and an htmx category dropdown per
row, add/edit (spent/received), detail, delete, transfer pages. Core and banking tests now count
only their own audit events, since new users get audited categories. 214 tests pass, ruff clean,
preflight OK, Chromium ran every page and action with no CSP, console or page errors.
Files: apps/transactions/, templates/transactions/, templates/base.html,
templates/banking/account_detail.html, config/, tests/test_cross_user_access.py,
apps/core/tests/test_services.py, apps/banking/tests/test_services.py
Next: Import pipeline with the BMO CSV parser (Milestone 1 task 7), which needs a BMO sample
header row (fake data) from you.

## 2026-10-23: Import pipeline with the BMO CSV parser
Changed: New `apps/imports`: `ImportBatch` (account, parser, file SHA-256, status, counts, dates)
and `ImportRow` (raw text encrypted, deleted on confirm or discard). Parsers detect BMO bank account
and credit card CSVs by header (built from BMO's documented layouts, as you chose, since no sample
was available; the credit card sign is flipped), keep only date, amount and description, and skip
other lines; 4 MB and 3,000 rows max. `cleaning` strips 5+ digit runs and grouped card numbers,
BMO codes and store numbers, and turns e-transfers into "E-transfer (sent/received)". Pages:
imports list, upload, review (include tick + category per row; a changed pick teaches the rule),
discard and undo confirms, plus a same-file warning (any account). `Transaction.import_batch`
added; undo deletes the batch's transactions and unlinks transfer halves. Raised
FILE_UPLOAD_MAX_MEMORY_SIZE to 5 MB (the memory-only handler drops anything bigger) and
DATA_UPLOAD_MAX_NUMBER_FIELDS for long reviews. 300 tests pass, ruff clean, preflight OK, Chromium
ran upload, review, confirm, duplicate warning, discard and undo with no CSP, console or page errors.
Files: apps/imports/, templates/imports/, apps/transactions/ (import_batch, imported-transaction
services), config/settings/base.py, config/urls.py, templates/base.html,
tests/test_cross_user_access.py
Next: Check the BMO layouts against a real export's header row (fake data) and adjust
`apps/imports/parsers/bmo.py` if they differ. Then the daily cron skeleton (Milestone 1 task 8).

## 2026-10-23: Daily cron skeleton
Changed: `/cron/daily/` (GET only, no login) checks `Authorization: Bearer <CRON_SECRET>` in
constant time and answers a bare 401 otherwise, including every request while CRON_SECRET is unset
(test settings force it empty). `core.cron` is the job registry (`@register`, one transaction per
job per active user, failures rolled back and logged by job name and user ID only) and
`core.timebudget.TimeBudget` stops the run at 240s; leftover users wait for the next run. The
first job, `purge_stale_imports`, discards batches left waiting for review for 7 days (rows and raw
text deleted, audited as system). Rejection tests cover a missing header, wrong scheme, wrong or
padded secret, unset secret and POST. 329 tests pass, ruff clean, preflight OK, the dev server
answers 401 with no secret.
Files: apps/core/ (cron, timebudget, views, tests/test_cron.py), apps/imports/ (cron, apps,
services, tests), config/settings/base.py, config/settings/test.py, config/urls.py,
tests/test_cross_user_access.py
Next: CIBC and Wealthsimple CSV parsers (Milestone 1 task 9), which need sample header rows (fake
data) from you. Still open: check the BMO layouts against a real export's header row.

## 2026-10-23: CIBC and Wealthsimple CSV parsers, multi-file review
Changed: CIBC bank and credit card parsers (no header: recognised by the first line's date,
description, debit, credit shape; the card column is never read) and Wealthsimple Cash and
investment activity parsers (buys and sells skipped, rows in another currency than the account
refused), all built from documented layouts as you chose. Each layout names its bank, and the
review warns when that isn't the account's institution. Cleaning strips CIBC channel prefixes and
hides names in Wealthsimple person-to-person transfers. New `ImportGroup`: the upload page picks
several files with an account each and an Alpine component (`static/js/imports.js`) sends them
one request at a time to `/imports/new/file/`; one review at `/imports/review/<id>/` confirms
them all in one transaction (3,000-row cap per review), and "Add more files" or no-JS upload adds
one file. A data migration gave old batches a group each. 377 tests pass, ruff clean, preflight
OK, Chromium ran the multi-file upload (including a failing file), review, add more, discard one,
confirm and the no-JS upload with no CSP or page errors (one expected 400 for the bad file).
Files: apps/imports/ (parsers/, cleaning, models, migrations 0002-0003, services, forms, views,
urls, tests), templates/imports/, templates/base.html, static/js/imports.js,
tests/test_cross_user_access.py
Next: Check the BMO, CIBC and Wealthsimple layouts against real export header rows (fake data).
Then the column-mapping screen (Milestone 1 task 10).

## 2026-10-23: Project skill write-migration
Changed: Added the write-migration project skill (nullable field first, `makemigrations --noinput`,
RunPython backfill with historical models, a hand-written second migration to make it required so
Postgres doesn't fail on pending trigger events, drift check, backfill tried on a scratch SQLite
DB), copying the ImportGroup migrations. You approved it after the CIBC and Wealthsimple task.
Files: .claude/skills/write-migration/SKILL.md, docs/architecture.md
Next: Column-mapping screen (Milestone 1 task 10). Still open: check the BMO, CIBC and Wealthsimple
layouts against real export header rows.

## 2026-10-23: Column-mapping screen
Changed: An unrecognised CSV now gets a mapping form (date column and format, description,
one amount column or money out/in columns, optional currency) with up to 3 example values per
column (identifiers stripped) and guessed columns. Files with no header row are mapped too, with
column names you type. New `ColumnMapping` (header blind index, encrypted column names), used
automatically for later files after the built-in layouts: header files by their header, files
with no header row by their first line's shape. With JS each file gets its own mapping panel
and is sent again with the mapping; without JS the file is picked again once. Mappings are saved
only when they read rows, and can be listed, edited and deleted at /imports/mappings/. Migration
0004 (new model, `ImportBatch.mapping`, parser choice `column_mapping`). The browser check found
two bugs, both fixed: Alpine's CSP build has no `x-html` (the component inserts the HTML), and
radio buttons from several panels were one group (now a dropdown). 428 tests pass, ruff clean,
preflight OK, Chromium ran both upload paths, review, edit and delete with no CSP or page errors
(only the expected 400s for the mapping answers).
Files: apps/imports/ (parsers/mapped.py, parsers/__init__.py, models, migration 0004, services,
forms, views, urls, tests/test_mappings.py), templates/imports/ (partials/mapping_fields.html,
mapping_*.html, upload, review, detail, list), static/js/imports.js,
tests/test_cross_user_access.py
Next: Import intelligence (Milestone 1 task 11). Still open: check the BMO, CIBC and Wealthsimple
layouts against real export header rows.

## 2026-10-23: Import intelligence
Changed: Merchant cleanup drops processor prefixes, store numbers, trailing city/province and
"(REFUND)", and title-cases all-caps names. New `transactions.rules.Categorizer`: exact learned
rules (1.00), similar-name learned matches (0.60) and 141 built-in keywords (0.70); below 0.80
the review says "Check", and keeping it teaches the rule. Duplicates in the same account (saved or
waiting for review) start unticked with an "Already imported" link. Transfers between your
accounts are proposed on the review (Transfer category, "Transfer with <account> on <date>") and
linked on confirm. Migration imports 0005 (7 nullable `ImportRow` fields). The rows of a group are
now deleted after linking. 496 tests pass, ruff clean, preflight OK, Chromium ran the review and
confirm (duplicate unticked and skipped, transfer linked) with no CSP or page errors.
Files: apps/imports/ (cleaning, intelligence, models, migration 0005, services, forms, views,
tests/test_intelligence.py), apps/transactions/ (rules.py, services, tests/test_rules.py),
templates/imports/import_group.html
Next: Budgets (Milestone 1 task 12). Still open: check the BMO, CIBC and Wealthsimple layouts
against real export header rows.

## 2026-10-23: Budgets
Changed: New budgets app: one CAD budget per expense category (daily, weekly or monthly, start
and optional end date), created, edited and deleted at /budgets/. The overview has Daily, Weekly
and Monthly tabs with previous/next, and each row says "$180.00 of $250.00" with a `<meter>` bar,
the amount left or "Over by", and a link to that category's transactions for the period. Other
period lengths are converted by a daily rate (marked ≈; changed from the plan's × 12 ÷ 52, see
decisions). Spending is net of refunds, includes subcategories, CAD only with USD rows counted in
a note. Totals and spending outside budgets are shown. Deleting a category deletes its budget; a
budgeted category's kind is locked. Migration budgets 0001. 535 tests pass, ruff clean, preflight
OK, Chromium ran create, all three views, previous/next, edit, delete and the category delete page
with no CSP, console or page errors.
Files: apps/budgets/ (models, periods, summary, services, forms, views, urls, migration 0001,
tests/), templates/budgets/, apps/transactions/services.py,
templates/transactions/category_confirm_delete.html, templates/base.html, config/,
tests/test_cross_user_access.py
Next: Basic charts dashboard (Milestone 1 task 13). Still open: check the BMO, CIBC and
Wealthsimple layouts against real export header rows.

## 2026-10-24: Project skill merge-task
Changed: Added the merge-task project skill (re-run the gate, merge main in, push, open a PR into
main, merge it with a merge commit, fast-forward the branch) at your request, and a CLAUDE.md
"After every task" line so it runs after every task's commit. Logged the decision, including that
it needs revisiting once Vercel deploys from main.
Files: .claude/skills/merge-task/SKILL.md, CLAUDE.md, docs/architecture.md, docs/decisions.md
Next: Basic charts dashboard (Milestone 1 task 13).


## 2026-10-24: Basic charts dashboard
Changed: The home page is now a dashboard for one month (this month by default, with previous and
next). It has a donut of spending by top-level category, monthly spending by category for 12
months (lines or stacked bars, with a toggle; top 8 plus "Everything else"), and income vs
expenses with a net line. Every chart has a "Show as table" with the same numbers and a CAD-only
note that counts USD rows. New insights app: aggregations in Python and Decimal, and three
read-only DRF endpoints under /insights/api/ (DRF 3.18.3, session auth, JSON only, amounts as
strings). `OwnedViewSetMixin` is put off until the first model viewset (see decisions). 585 tests
pass, ruff clean, preflight OK. Chromium drew all three charts, the toggle, previous/next and
an empty month with no CSP, console or page errors.
Files: apps/insights/ (charts, serializers, views, urls, tests/), templates/insights/dashboard.html,
static/js/charts.js, config/settings/base.py, config/urls.py, requirements.txt,
templates/base.html, apps/core/views.py, tests/test_cross_user_access.py
Next: Milestone 2 task 1 (BYO Plaid credentials). Still open: check the BMO, CIBC and
Wealthsimple layouts against real export header rows.

## 2026-10-24: Project skill add-chart
Changed: Added the add-chart project skill at your request: a Decimal aggregation, a string-amount
serializer and read-only `ChartView`, a table fallback, a `charts.js` component, cross-user
exemptions, tests and a browser check, copying the dashboard's three charts, with the gotchas
from that task (Alpine proxies, cached templates, date-dependent tests, "Other").
Files: .claude/skills/add-chart/SKILL.md, docs/architecture.md
Next: Milestone 2 task 1 (BYO Plaid credentials).

## 2026-10-24: UI design pass added to the roadmap
Changed: Added a UI design pass as Milestone 2's first task, at your request: a self-hosted
stylesheet, uncluttered layout, grouped navigation (Overview, Money, Planning, account menu),
mobile menu, light and dark themes, consistent components, accessibility. Logged in decisions.
Files: docs/roadmap.md, docs/decisions.md
Next: UI design pass (Milestone 2 task 1), then BYO Plaid credentials.

## 2026-10-24: UI design pass
Changed: Every page uses one hand-written stylesheet (static/css/app.css, light-dark() colour
tokens, system fonts) and a new layout: a left sidebar grouped into Overview, Money and Planning
(defined once in `core.navigation`, current section marked with aria-current), a Menu button under
900px, an account menu (2FA, password, System/Light/Dark theme saved in a cookie, sign out), a
skip link and focus rings. Pages got headers with action buttons, cards, number columns,
scrollable tables, empty states with a call to action, danger buttons on deletes, stat tiles on
budgets, and the dashboard charts follow the theme. allauth's sign-in pages are a centred card.
New tests: no inline styles or scripts in any template, WCAG contrast of every token pair in both
themes, navigation, and the theme view. 721 tests pass, ruff clean, preflight OK. Chromium
opened 42 pages at desktop and mobile width in light and dark (168 loads) with no CSP violations,
page errors or horizontal scroll, and the menu, the chart toggle, the theme switch and the skip
link all worked.
Files: static/css/app.css, static/js/layout.js, static/js/charts.js, templates/ (all pages,
base.html, allauth/layouts/entrance.html, allauth/elements/button.html), apps/core/navigation.py,
apps/core/context_processors.py, apps/core/views.py, config/urls.py, config/settings/base.py,
tests/test_design.py, apps/core/tests/test_layout.py, tests/test_cross_user_access.py
Next: BYO Plaid credentials (Milestone 2 task 2).


## 2026-10-24: BYO Plaid credentials
Changed: New `plaid_sync` app with plaid-python 45.0.0 behind a thin client. Each user saves their
own Sandbox and Production keys (encrypted, only the last 4 shown, never shown back even after a
rejected save) on a Bank connections page under Money. Plaid checks keys with /institutions/get
before they're saved (connected, sandbox_only, or rejected and not stored). Keys can be re-checked,
replaced (a new secret keeps items; another client ID needs a tick and revokes the old items with
the old keys first) and deleted (revokes items). A minimal PlaidItem exists so revoking is real
and tested. Added `seed_dev_credentials` (DEBUG only), a test that no app code or settings name
the dev-only keys, a conftest guard so no test reaches Plaid, and cross-user cases. Your Sandbox
keys passed through the app's own client. 791 tests pass, ruff clean, preflight OK. Chromium ran
check again, a rejected replace, delete and connect against real Sandbox in light, dark and
mobile with no CSP violations or page errors.
Files: apps/plaid_sync/ (models, client, services, forms, views, urls, migration, command,
tests), templates/plaid_sync/, apps/core/services.py, apps/core/navigation.py, config/,
requirements.txt, conftest.py, tests/test_no_global_keys.py, tests/test_cross_user_access.py
Next: Plaid Link flow (Milestone 2 task 3).

## 2026-10-24: Plaid Link flow
Changed: A Link page per set of connected keys opens Plaid Link (Transactions, optional
Investments, CA, 730 days, webhook URL when the app is on https), exchanges the public token and
saves the item before loading its accounts, so a failure can't lose it ("Load accounts" retries).
Each CAD or USD account becomes an Account mapped from Plaid's type and subtype, with identifiers
stripped and only a 4-digit mask kept. Bank connections lists institutions and their accounts,
with Disconnect per institution; disconnecting or deleting keys keeps the accounts and history,
unlinked. cdn.plaid.com is allowed on the Link page only. Plaid accounts can't change currency.
Real Sandbox, through the app's client: link token, exchange, 14 accounts mapped, refresh adds
none, revoke keeps the accounts. Wealthsimple (Canada) is on Plaid (logged). 874 tests pass, ruff
clean, preflight OK. Chromium: the pages in light, dark and mobile with no CSP violations or page
errors. This environment's network policy blocks cdn.plaid.com, so a stub stood in for Plaid's
widget and handed our JS a real Sandbox public token; the real Link UI is still untested.
Files: apps/plaid_sync/ (models, client, mapping, services, views, urls, migration 0002, tests),
apps/banking/ (models, forms, services, migration 0002, tests), templates/plaid_sync/,
templates/banking/, static/js/plaid_link.js, static/css/app.css, tests/test_cross_user_access.py
Next: Transactions sync (Milestone 2 task 4). Try one real Link run locally, or add cdn.plaid.com
to the cloud environment's allowed domains. Linking the same bank twice makes duplicate accounts.

## 2026-10-24: Project skill add-plaid-call
Changed: Added the add-plaid-call project skill at your request: a client wrapper that takes the
owner's keys and returns dataclasses, its fake_plaid stand-in, a service mapping Plaid errors,
tests that parse answers into plaid-python's models, and a real Sandbox run on a scratch DB, with
the gotchas from the Link task (complete fake answers, Chromium's proxy flags, cdn.plaid.com).
Files: .claude/skills/add-plaid-call/SKILL.md, docs/architecture.md
Next: Transactions sync (Milestone 2 task 4).

## 2026-10-24: Transactions sync
Changed: Plaid transactions sync page by page with the cursor saved per page, so any trigger
resumes; amounts come in as Decimal. Pending rows post in place keeping your edits; modified and
removed rows follow Plaid. Synced rows get identifier stripping, merchant cleanup (e-transfer
names hidden), your learned rules, then Plaid's category mapped to the defaults, then keyword
rules. Transfers link only when a half looks like a transfer and the match is mutual. Sync now
on Bank connections, and the dashboard syncs stale banks after it loads. Pending badge on
transactions. Real Sandbox (dynamic user): 331 rows, 12 pending; a re-sync changed nothing.
936 tests pass, ruff clean, preflight OK. Chromium: dashboard notice, Sync now, transactions
and detail in light and dark/mobile with no CSP violations or page errors.
Files: apps/plaid_sync/ (client, categories, sync, views, urls, migration 0003, tests),
apps/transactions/ (models, rules, services, migration 0003), apps/insights/views.py,
templates/ (plaid_sync, insights dashboard, transactions), tests/test_cross_user_access.py
Next: Balances and investments (Milestone 2 task 5). Seen in Sandbox: merchant names from
descriptions keep phone numbers (Milestone 3 cleanup v2), and payments into loan or credit
accounts count as income until transfer dedupe/matching covers them.

## 2026-10-24: Balances and investments
Changed: Every sync (and Load accounts) records today's balance per Plaid account from Plaid's
cached /accounts/get balances (current; available for cash accounts without one). Items with
Investments also get today's holdings snapshot (Security, HoldingSnapshot) and investment
transactions (InvestmentTransaction: buys, sells, cash, fees; contributions or deposits into a
TFSA, FHSA or RRSP flagged) from a 730-day range, then a week's overlap; a range cut short
repeats. Investment accounts show holdings with totals per currency, recent activity and
contributions this year; balances show their source. Real Sandbox (Tartan-Dominion): 14
balances, 13 holdings in 2 accounts, 1,170 investment rows with the right signs, 146
contributions flagged; a re-sync added nothing. 998 tests pass, ruff clean, preflight OK.
Chromium: TFSA, RRSP and chequing pages in light and dark/mobile, no CSP violations or page errors.
Files: apps/banking/ (models, services, views, migration 0003, tests), apps/plaid_sync/
(client, balances, investments, sync, services, migration 0004, tests),
templates/banking/account_detail.html, static/css/app.css
Next: Webhooks + Plaid cron job (Milestone 2 task 6). Seen in Sandbox: a CAD RRSP holding USD
securities, so its contributions total is in USD; totals in CAD wait for FX. Plaid "cancel"
rows aren't netted against what they cancel yet.

## 2026-10-24: Webhooks + Plaid cron job
Changed: /plaid/webhook/ takes only Plaid-signed webhooks (PyJWT: ES256, key by kid with the item
owner's keys and cached, iat within 5 minutes, body SHA-256); anything else gets a bare 400 and
nothing is stored. Verified ones are recorded as WebhookEvents (codes only), new-data webhooks
request a sync and try 6 seconds of it (the rest left to the dashboard or cron), and item
webhooks set login_required, error, pending_expiration, revoked or ok. A working sync no longer
clears pending_expiration or revoked. The `plaid_sync` daily job syncs items older than 12 hours
or requested and purges events after 90 days; cron jobs can now register with atomic=False so a
sync's saved pages survive. ngrok dev notes in architecture.md. 1059 tests pass, ruff clean,
preflight OK; mutation check: disabling the body-hash, iat or key-expiry checks fails tests.
Real Sandbox: /webhook_verification_key/get accepts the owner's keys (unknown kid answers
INVALID_WEBHOOK_VERIFICATION_KEY_ID); no real webhook could reach this container, so end-to-end
delivery is untested until an ngrok run.
Files: apps/plaid_sync/ (webhooks, cron, client, models, sync, views, urls, apps, migration
0005, tests), apps/core/cron.py, requirements.txt, tests/test_cross_user_access.py
Next: Reconnect banner (Milestone 2 task 7). Try one ngrok run with /sandbox/item/fire_webhook.
Items linked over http have no webhook URL (/item/webhook/update isn't built).

## 2026-10-24: Reconnect banner
Changed: Items that are login_required, pending_expiration or revoked, or whose consent ends within
7 days (or has ended), get a banner on every signed-in page linking to a new Reconnect page
(/plaid/items/<pk>/reconnect/), which opens Link in update mode (same item, same access token,
no Trial slot used, webhook URL set when https). Afterwards /accounts/get must answer before the
item is ok again (consent expiry refreshed, new accounts added, sync requested). A revoked item
Plaid won't reopen is told to Disconnect and link again; nothing is removed automatically. Bank
connections shows the reason and a Reconnect button. refresh_accounts now shares its load/save
helpers with finish_reconnect. 1105 tests pass, ruff clean, preflight OK; dropping the ok/sync
update fails tests. Real Sandbox: update-mode tokens for a healthy item and one put into
login_required by /sandbox/item/reset_login; finishing before Link answers ITEM_LOGIN_REQUIRED and
keeps the status. Chromium: banner on dashboard, accounts and Bank connections and the Reconnect
page in light and dark/mobile, no CSP violations or page errors (only cdn.plaid.com blocked).
Files: apps/plaid_sync/ (client, models, services, views, urls, context_processors, tests),
config/settings/base.py, templates/base.html, templates/plaid_sync/ (reconnect, connections),
static/js/plaid_link.js, tests/test_cross_user_access.py
Next: Dedupe Plaid vs imported transactions (Milestone 2 task 8). Link update mode itself is
untested end to end (cdn.plaid.com blocked here): try it once locally with a reset_login item.
Revoked-item behaviour in update mode is unverified against Plaid's docs (blocked here).

## 2026-10-24: Dedupe Plaid vs imported transactions
Changed: `transactions/dedupe.py` matches a Plaid row and a statement row in the same account:
same amount, at most 3 days apart, a similar merchant (same text or key, a shared distinctive
word, or a close spelling, generic words like "payment" ignored), most similar then closest,
each the other's best; a tie between different rows keeps both, alike rows (two coffees) pair
off. Sync merges a new row into its imported match (`merge_duplicate`: the imported row takes
the Plaid ID, date, pending flag and bank text, keeps merchant, category and notes, becomes a
Plaid row undo no longer removes; summary says "N matched to imported transactions"). The import
review flags rows Plaid already synced ("Already synced from Plaid", unticked). New "Merge into
Plaid account" on manual accounts (`/banking/accounts/<pk>/merge/`, `banking/merge.py`): moves
transactions, imported files and balances (Plaid's balance wins a shared date), unlinks
transfers between the two, merges repeats, archives the manual account; refused with files
waiting for review. Overlapping fixture: bmo_bank_plaid_overlap.csv against Plaid rows.
1131 tests pass, ruff clean, preflight OK. Chromium: merge button, form, redirect message and
the empty state (dark/mobile), no CSP violations or page errors.
Files: apps/transactions/ (dedupe, services, tests), apps/plaid_sync/ (sync, tests/test_dedupe),
apps/imports/ (intelligence, fixture), apps/banking/ (merge, forms, views, urls),
templates/banking/ (account_merge, account_detail), templates/imports/import_group.html,
tests/test_cross_user_access.py
Next: FX (Milestone 2 task 9). Manual rows are never deduped against Plaid (only imported ones);
merging is one request with no time budget, untested on years of history against Neon.

## 2026-10-24: FX (Bank of Canada rates)
Changed: `core.ExchangeRate` and `core/fx.py`: Valet FXUSDCAD reads, `ensure_rates` fills only
missing dates on demand (hourly retry limit, never raises), `RateTable`/`to_cad` (own date or
nearest earlier, half-up per amount). New `cron.register_global`; the `fx_rates` job runs once
per daily run. Budgets and charts count USD rows at the transaction-date rate; rows with no rate
are left out and counted (`usd_left_out` became `unconverted`, also in the chart JSON). Account
list, balance history and holdings totals show "≈ CAD" for USD. 1169 tests pass, ruff clean,
preflight OK. Real Valet: 498 rates for two years. Chromium (light, dark/mobile): accounts,
account detail, budgets and dashboard with live on-demand rates, no CSP violations or page
errors; found and fixed a rule that skipped already-published rates.
Files: apps/core/ (fx, cron, models, apps, migration 0002, tests/test_fx, test_cron, fixture),
apps/budgets/summary.py, apps/insights/ (charts, serializers), apps/banking/views.py,
templates/ (budgets/overview, insights/dashboard, banking/account_list, account_detail),
conftest.py, tests in budgets, insights, banking, imports
Next: Net worth dashboard (Milestone 2 task 10), which can use `fx.rates_for` for USD balances
and holdings. The transactions list still shows USD rows in USD only.

## 2026-10-24: Framework: auto-continue
Changed: Took the claude-framework auto-continue change (PR #1 there) into this repo's copy.
New `Auto-continue` setting (on in .claude/framework-settings.md, `default` in CLAUDE.md) and
`/auto-continue` toggle. With it on, /build no longer waits for plan approval, stops only for
decisions that need you (open product questions, going against a logged decision, keys or samples,
checks it can't fix, skill suggestions), and runs each next task in the milestone in a fresh
subagent, stopping at the milestone's end. Not yet tried in a live chain.
Files: .claude/skills/build/SKILL.md, .claude/skills/auto-continue/SKILL.md,
.claude/framework-settings.md, CLAUDE.md
Next: Net worth dashboard (Milestone 2 task 10), the last task in Milestone 2, so a chain
started there stops after it.

## 2026-10-24: Net worth dashboard
Changed: `banking/networth.py` (summary, over_time, allocation; Decimal, CAD, debt subtracted,
archived and excluded accounts left out, USD at the valued day's rate, no-rate rows counted). New
Net worth page in the sidebar's Overview (`/net-worth/`): totals, a stacked bar per account type
with a net worth line over 12 month-ends, by-type table, allocation donut by security type
("Balance only" for manual investment accounts), accounts by type, table fallbacks. Endpoints
`chart_net_worth` and `chart_allocation`. Made the dashboard's "only your numbers" test look
for "$777" (the CSRF token could contain 777). 1199 tests pass, ruff clean, preflight OK.
Chromium (light, dark/mobile, empty, signed out): both charts draw, no CSP violations or page
errors. Built under auto-continue without a plan stop; choices in decisions.md.
Files: apps/banking/networth.py, apps/insights/ (views, serializers, urls, tests/test_net_worth,
test_views), templates/insights/net_worth.html, static/js/charts.js, apps/core/navigation.py,
config/urls.py, tests/test_cross_user_access.py
Next: Milestone 2 is done. Milestone 3 task 1: PDF statements (likely needs sample PDF layouts from you).

## 2026-10-24: PDF statements
Changed: Generic in-memory PDF reader (`imports/parsers/pdf.py`, pdfplumber 0.11.10): finds the
table header by its column names (two-line headers too), drops everything above it on each page,
splits lines into columns by position, joins wrapped descriptions, ISO dates with the year
inferred from page 1, "CR"/trailing-minus amounts. It feeds the same parse loop as CSVs, so a
table it can't name goes to the column-mapping screen. Bank named from page 1 (new parser values
bmo_pdf, cibc_pdf, wealthsimple_pdf, pdf_statement; migration 0006), single-amount sign flipped
for debt accounts. New `manage.py pdf_layout <file>` prints a masked layout to paste back. Upload
accepts PDFs. reportlab draws the fake test PDFs. 1250 tests pass, ruff clean, preflight OK.
Chromium: uploaded a fake PDF to the review, no CSP violations or page errors. Built under
auto-continue after you picked "generic parser + dump tool".
Files: apps/imports/parsers/ (pdf.py, __init__.py), apps/imports/management/commands/pdf_layout.py,
apps/imports/ (models, services, forms, migration 0006, tests/pdfs.py, tests/test_pdf.py),
templates/imports/import_list.html, requirements.txt, requirements-dev.txt
Next: Run `manage.py pdf_layout` on one statement of each kind (BMO chequing and Mastercard,
CIBC chequing and Visa, Wealthsimple) and paste the output so the reader can be tuned. Next
task: Merchant cleanup v2 (Milestone 3 task 2).

## 2026-10-24: Merchant cleanup v2 and e-transfer labels
Changed: Cleanup v2 ("TST-PIZZA NOVA 1234 TOR" is "Pizza Nova"; reference codes, payee account,
masked and phone numbers, long digit strings and "BILL PAYMENT" dropped; Plaid names stripped
too). Stored bank text also loses 5+ digit groups split by spaces or dashes. Your label design:
"Label this person" on an e-transfer's page stores a `MerchantLabel` (blind index of the
counterparty plus the label), relabels that person's rows sent and received (Wealthsimple
transfers too) and future imports and syncs; Labels page under Planning to rename or delete.
New `Transaction.counterparty_hash` (migration 0004, no data migration). `manage.py
backfill_merchants [--dry-run] [--email]` rewrites only merchants that still equal the frozen v1
output, fills hashes, applies labels, copies rules. 1324 tests pass, ruff clean, preflight OK.
Chromium (light, dark/mobile): detail form, Labels, rename and delete pages, no CSP violations
or page errors. Built under auto-continue; choices in decisions.md.
Files: apps/imports/ (cleaning, legacy_cleaning, services), apps/transactions/ (models,
labels, services, forms, views, urls, migration 0004, backfill_merchants, tests), apps/plaid_sync/sync.py,
apps/core/navigation.py, templates/transactions/ (detail, label pages), tests/test_cross_user_access.py
Next: Counterparty extraction is built on fake fixture wording and may need tuning against real
statements. Run `backfill_merchants --dry-run` then `backfill_merchants` on existing data. Next
task: Redaction scanner (Milestone 3 task 3).

## 2026-10-24: Redaction scanner
Changed: New `apps/ai` app (registered, no models) with `scanner.py`: `scan()` walks nested
payloads (strings, numbers, dict keys) and returns findings with kind, span and path only;
`kinds()` for the block log, `redact_payload()` for the audit copy. Detects card numbers
(Luhn, grouped or inside longer runs), long digit strings, transit/institution/routing formats,
Canadian postal codes and ZIP+4, emails, phones, SIN (Luhn or labelled), Plaid tokens and API
key/secret shapes; dates, decimal amounts and UUIDs pass. Thresholds in decisions.md. 90 new
unit tests; 1414 tests pass, ruff clean, preflight OK. No UI. Built under auto-continue.
Files: apps/ai/ (apps.py, scanner.py, tests/test_scanner.py), config/settings/base.py
Next: AI settings page (Milestone 3 task 4): the allowed list's extended wording needs your OK.

## 2026-10-24: AI settings page
Changed: New AI settings page at `/ai/` (account menu): toggle (off by default; on needs a working
key for the default provider), your approved allowed/never lists word for word plus the
no-training rule, one card per provider with last-4 hints, Replace, Delete and a setup guide (Groq
with zero data retention, optional Cloudflare, optional Anthropic with a monthly spend limit), and
a model per task. `AISettings` and `LLMCredential` in `apps/ai` (migration 0001); `keycheck`
validates the user's own key by listing the provider's models (urllib, no SDK, stubbed in tests,
blocked in the root conftest); rejected or unchecked keys are never saved; deleting the default
provider's key turns AI off. `routing.py` holds tasks, offered models and defaults. Groq's live
model list no longer has the Llama models from "AI model routing per task", so Groq's small default
is now `openai/gpt-oss-20b` (logged as a new decision for you to see). Real Groq accepted the dev key
and rejected a fake one through the page. 1485 tests pass, ruff clean, preflight OK. Chromium
(light, dark/mobile): settings, guides, add/rejected key, models, delete confirm, no CSP
violations or page errors. Built under auto-continue; choices in decisions.md.
Files: apps/ai/ (models, keycheck, routing, data_rules, services, forms, views, urls, migration
0001, tests), templates/ai/, templates/base.html, config/urls.py, conftest.py,
tests/test_cross_user_access.py
Next: Cloudflare and Anthropic model IDs and the Cloudflare small default are from documentation,
unverified (the gateway task checks them live). `seed_dev_credentials` doesn't seed LLM keys yet
(the gateway task needs it). Next task: LLM gateway (Milestone 3 task 5).

## 2026-10-24: LLM gateway
Changed: `ai.gateway.call` is the only LLM path: AI on, route (a pick without a working key falls
back to the default provider), per-task max_tokens, monthly token cap (default 1,000,000, set on
the new AI activity page at /ai/activity/), scanner blocks (pattern types only, no payload), 429
backoff inside the caller's TimeBudget, refused keys marked invalid, strict schema checks of tool
calls and JSON answers (`ai/schema.py`), redacted encrypted `LLMCallLog` and monthly `AIUsage`.
Adapters in `ai/providers/` (openai 3.37 for Groq and Cloudflare, anthropic 2.3) pass the
user's key and base URL explicitly, so SDK environment fallbacks never apply. Import-guard test;
the no-global-keys test now also covers the SDK fallback names and any environment read in
apps/. `seed_dev_credentials` seeds LLM keys too; new `check_ai_models` (DEBUG) compares routing
with live lists. Live: Groq list has all three models; real Groq answered a small JSON
categorization and a large tool call through the gateway, and a card number was blocked. The
Cloudflare small default stays `@cf/meta/llama-3.1-8b-instruct-fast`. 1581 tests pass, ruff
clean, preflight OK. Chromium (light, dark/mobile): AI settings and activity pages, limit form,
no CSP violations or page errors. Built under auto-continue; choices in decisions.md.
Files: apps/ai/ (gateway, providers/, schema, models, migration 0002, services, keycheck,
routing, views, forms, urls, check_ai_models, tests), templates/ai/ (activity, settings),
apps/plaid_sync/management/commands/seed_dev_credentials.py, conftest.py, requirements.txt,
tests/ (test_import_guards, test_no_global_keys, test_cross_user_access)
Next: Cloudflare and Anthropic model IDs are not confirmed live (no keys here; Cloudflare's docs
are blocked from this session): add those keys and run `check_ai_models --email <you>`. Cloudflare
chat through the OpenAI-compatible endpoint is untested live. Call logs have no retention purge
yet. Next task: Leak tests (Milestone 3 task 6).

## 2026-10-24: Leak tests
Changed: `tests/leak/` runs salted fake statements (5 new CSVs, the import tests' CSVs, a PDF
whose header has a name, address, account number, email, phone and SIN) and salted Plaid
payloads through import, cleanup and sync, then checks every prompt builder and the exact
bytes each provider SDK would send through the gateway (mock transport, all three providers)
for scanner kinds and planted names/streets. Real leaks found and fixed: merchant names kept
postal codes, emails, street addresses and long opaque codes (and Plaid merchant names the
same); cleanup now drops street addresses and anything the scanner flags. New
`ai/prompt_data.py` (`transaction`, `account`) is the AI's only view of stored rows. Coverage
guards fail when a prompt_data builder or a function calling `gateway.call` has no leak case.
1618 tests pass, ruff clean, preflight OK. Built under auto-continue; choices in decisions.md.
Files: apps/ai/prompt_data.py, apps/imports/cleaning.py, tests/leak/, apps/ai/tests/
test_prompt_data.py, apps/imports/tests/test_cleaning.py, docs/architecture.md
Next: AI suggestions must build prompts from `prompt_data.transaction` and add its gateway
caller to `GATEWAY_CALLER_CASES`; chat must add builders for the financial profile, spending,
budgets, income/expenses and holdings to `prompt_data` with `BUILDER_CASES` entries, plus its
gateway callers and the user's typed messages. Known gaps the scanner can't see: a person's
name in a non-transfer merchant (e.g. a PayPal handle like "PAYPAL *JQUINLAN") and user-typed
labels or category names. Next task: AI suggestions (Milestone 3 task 7).

## 2026-10-24: AI suggestions
Changed: Your processor decision first: `prompt_data.transaction` sends only "PayPal", "Venmo",
"Cash App", "Wise" (and Zelle, Apple Cash, Revolut) for those rows (`cleaning.p2p_processor`),
the app still shows the merchant, and such rows never get a tidier name; leak fixtures now carry
"PAYPAL *JQUINLAN" and three more handles. New `ai/suggestions.py`: queued rows (uncategorized or
low-confidence rule/Plaid, never user/learned rules or transfers) go in batches of 20 to the
small model (`categorize`, `merchant_names`, strict JSON) from htmx runs on the review, the new
AI suggestions page and the transactions list, and a daily cron job; 429s leave them queued.
The review starts on the AI's category (marked AI) with a ticked "Rename to …"; saved rows get
Accept/Dismiss/Accept all. Accepting teaches an AI rule (never over a learned one) and a name
becomes a `MerchantAlias` for later imports and syncs. Live Groq run found two bugs, fixed: a
typed postal-code-shaped merchant blocked a whole batch, and answers were misaligned when a row
was skipped. 1694 tests pass, ruff clean, preflight OK. Chromium (light, dark/mobile): review,
suggestions, accept, accept all, transactions, live Groq answers, no CSP or page errors. Built
under auto-continue; choices in decisions.md.
Files: apps/ai/ (suggestions, cron, models, views, urls, prompt_data, migration 0003, tests),
apps/imports/ (cleaning, models, forms, views, services, migration 0007), apps/transactions/
(aliases, models, services, views, migration 0005), apps/plaid_sync/sync.py, templates/ai/,
templates/imports/import_group.html, templates/transactions/transaction_list.html,
static/css/app.css, tests/leak/, tests/test_cross_user_access.py
Next: Read-only chat Q&A (Milestone 3 task 8): its builders and gateway callers need leak
cases. Processor detection is pattern-based on fake wording; tune against real statements.

## 2026-10-24: Read-only chat Q&A
Changed: The gateway now sends tool results back to the model (all three adapters; provider tool
call IDs skip the scanner after a live Groq run showed them blocked as API keys). New
`ai/chat.py` and "Ask AI" pages at /ai/chat/ (htmx, works without JS, delete per chat): cached
`FinancialProfile`, six read-only tools over new `prompt_data` builders (accounts and net worth,
spending, budgets, income/expenses, holdings by type only, transaction search with cleaned
fields), up to 5 rounds in a 200s budget, flagged questions blocked and never stored, numbers the
app didn't compute flagged on the answer, education-only disclaimer and no picks. Activity page
gained a Chat filter. htmx no longer settles `style` (a CSP violation the browser check found).
Leak tests cover every new builder and the chat turn on all three providers. Live Groq answered
budget, transaction and holdings questions with the right numbers and refused a stock pick.
1770 tests pass, ruff clean, preflight OK; Chromium (light, dark/mobile) no CSP or page errors.
Built under auto-continue; chats kept until deleted (your call to change, see decisions.md).
Files: apps/ai/ (chat, gateway, providers/, prompt_data, models, migration 0004, views, urls,
templatetags/chat_text, tests), templates/ai/ (chat, chat_confirm_delete, partials/chat_panel,
activity), templates/base.html, static/css/app.css, apps/core/navigation.py, tests/leak/,
tests/test_cross_user_access.py
Next: Milestone 3 is done. Milestone 4 task 1: income periods and dated recurring expenses.

## 2026-10-25: PDF reader tuned against real statements
Changed: From your masked `pdf_layout` output for BMO, CIBC and Wealthsimple chequing: words
split by gaps as well as spaces (BMO's PDFs have none, so "Sep26" and "Amountsdeducted" ran
together and no header was found), a two-line header's first line can name the amount columns,
"deducted"/"added" column names, dates like "Sep26", rows without a date take the date above
(CIBC dropped same-day rows), en dash and minus-sign amounts (Wealthsimple's "–$9.99" were read
as text), "Closing totals" skipped. Masking fix: "price", "cash" and other words that are also
names are no longer kept, and months only just before a day, since your surname came through
unmasked. `pdf_layout --output <file>` writes UTF-8 (PowerShell's `>` garbled characters).
Fake-value tests copy each real layout. 1780 tests pass, ruff clean, preflight OK.
Files: apps/imports/parsers/pdf.py, apps/imports/management/commands/pdf_layout.py,
apps/imports/tests/ (pdfs.py, test_pdf.py), docs/architecture.md
Next: Re-run `pdf_layout` on the three statements to confirm, and on a BMO Mastercard and a
CIBC Visa statement when you have them. Then Milestone 4 task 1.

## 2026-10-25: PDF reader confirmed on real chequing statements
Changed: Re-ran `pdf_layout` on your BMO, CIBC and Wealthsimple chequing statements after the
tuning: BMO finds its two-line header and reads 19 transactions (opening balance and closing
totals skipped, a wrapped description joined), CIBC reads both transactions including the
same-day row, Wealthsimple reads all 23 with en dash amounts as money out. Masking held: no
names came through. Credit card statements are assumed to match chequing (your call), logged
in decisions.md. Docs only, no code change.
Files: docs/architecture.md, docs/decisions.md, docs/progress.md
Next: Milestone 4 task 1 (income periods and dated recurring expenses). Check a credit card
statement with `pdf_layout --output` whenever you want to.


## 2026-10-25: AI rate limits: pacing, lighter batches, clear message, progress bar
Changed: The gateway reads each provider's rate-limit headers (Groq/OpenAI-style, Anthropic,
retry-after; Groq's confirmed live), remembers them per user, provider and model in the cache
and, before any call, waits briefly inside the time budget or raises a "used up until 10:32"
error without sending. Suggestion batches are one compact call (category + allowed names,
strict schema, low reasoning on Groq gpt-oss, max_tokens 1,200 for 20 rows); processor and
leak rules unchanged. Live Groq, 20 rows: 197 → ~70-84 tokens a row used, 293 → 103 charged
against the minute limit. Suggestions page, review and transactions list show "Groq's rate
limit is used up for this minute. N of M rows done; carrying on at …", a progress bar, and
resume by htmx polling at the reset; chat shows the same clearer message. Browser check with
the dev key: paced at first, resumed by itself and finished 45 rows; no CSP or page errors.
1823 tests pass, ruff clean, preflight OK.
Files: apps/ai/ (ratelimits, gateway, providers/, routing, suggestions, views, tests),
templates/ai/partials/ (suggestion_notice, suggestion_progress), static/css/app.css,
tests/leak/test_leaks.py, tests/test_design.py, docs/
Next: Milestone 4 task 1 (income periods and dated recurring expenses).

## 2026-10-25: Income periods and dated recurring expenses
Changed: New `apps/planning`: IncomePeriod and RecurringExpense (encrypted labels, CAD, six
frequencies, dated start/end), audited services, create/edit/delete pages, an "All income and
expenses" list (ended ones marked), and a Monthly plan page in the Planning nav: a month's
income (each payment counted, so a biweekly cheque can land 3 times), recurring expenses,
budgets on top net of recurring in their category, left over or short by, and a 12-month cash
flow with running total. Gross income is counted as is with a note until the net pay estimator.
Cross-user cases added. 1866 tests pass, ruff clean, preflight OK, browser check clean
(desktop and mobile).
Files: apps/planning/, templates/planning/, config/, apps/core/navigation.py,
tests/test_cross_user_access.py, docs/
Next: Net pay estimator (Milestone 4 task 2).

## 2026-10-25: Net pay estimator
Changed: Federal + Ontario tax, CPP/CPP2, EI, surtax, Ontario tax reduction and Health Premium
in yearly tables (2025, 2026; later years use 2026 and say so). Your calls: each year's gross
periods are taxed together on what they pay that year (no co-op over-withholding), standard
credits plus federal tuition with carry-forward (new `TuitionYear`, migration 0002), side income
taxed like a job. The monthly plan and cash flow now count gross pay after estimated deductions.
A Net pay estimate page shows the year's breakdown, tuition used and carried, and a "try an
amount" form. Tests pin five hand-worked examples (2025 and 2026) to the cent. 1895 tests pass,
ruff clean, preflight OK, browser check clean (desktop and mobile; the breakdown table now fits a
phone).
Files: apps/planning/ (tax_tables, netpay, models, plan, views, forms, services, tests),
templates/planning/ (net_pay, tuition_*, partials/net_pay_breakdown, plan),
static/css/app.css, tests/test_cross_user_access.py, docs/
Next: AIProposal framework (Milestone 4 task 3). Add each new year's table from CRA's January
T4127 (copy the latest TaxTable).

## 2026-10-25: AIProposal framework
Changed: New `ai/proposals.py`: strict propose tools (add income period, add recurring expense,
set a category budget; money as text, categories by name), Django validation, a Python preview
(payments by month, totals, old vs new budget), pending AIProposal (encrypted, 7-day expiry,
re-checked when shown), confirm/reject/tweak (the app's own forms), and confirm applying through
services in one transaction as `Actor.ai` with the new `AuditEvent.proposal` link. The chat
offers the tools and shows proposal cards under its answer; `/ai/proposals/` lists them. No
delete or money tools. 1938 tests pass, ruff clean, preflight OK, browser check clean (chat
cards, list, tweak, confirm and reject; desktop and mobile).
Files: apps/ai/ (proposals, models, forms, chat, views, urls, migration 0005, tests),
apps/core/ (audit, models, migration 0003), templates/ai/ (proposal*, partials/proposal*,
chat, chat_panel), static/css/app.css, tests/test_cross_user_access.py, tests/leak/, docs/
Next: Natural-language updates in chat (Milestone 4 task 4).

## 2026-10-25: Natural-language updates as one bundle, and tightening this week
Changed: A chat answer's proposals are now one `ProposalBundle` (migrations 0006 with backfill
by answer, 0007 required) whose preview is the effect on projected monthly savings, from the
monthly plan with the unsaved changes (`Planner(user, changes)`, `compare`: gross pay after
estimated tax; average now vs with, change a month and over 12 months, each changed month).
Confirm all applies every pending one in one transaction; Reject all; items keep Tweak and
Leave out; the list groups bundles; the model gets the bundle's effect after each propose call
to quote. New `budgets/tighten.py` + `get_week_tightening` chat tool: per-category caps for
this week (usual 8-week average or the budget if lower, less 20%, down to $5, never below
spent; per day left; fixed costs left out). Chat drafts already over before today are refused
with the dates a year on; prompt says months without a year are the next ones. 1968 tests
pass, ruff clean, preflight OK, browser check clean (chat bundle, bundle page, list, Confirm
all, desktop and mobile). Live Groq: tightening answered; the co-op example proposed 2027 dates
but the model called the tools one per round and the third call was paced (see Next).
Files: apps/ai/ (proposals, chat, prompt_data, models, views, urls, migrations 0006-0007,
tests), apps/budgets/tighten.py (+ tests), apps/planning/plan.py (+ tests),
templates/ai/ (proposal_bundle, partials/proposal_bundle, partials/proposal_effect, chat_panel,
proposal, proposals), static/css/app.css, tests/leak/, tests/test_cross_user_access.py, docs/
Next: Decide the chat pacing on Groq's free 8K tokens/minute: each chat call is charged its
input plus max_tokens 4,000 up front and the gateway waits at most 20s, so a turn with three
model calls fails with "rate limit used up". Then AI eval (Milestone 4 task 5).

## 2026-10-25: Chat waits for Groq's rate limit instead of failing
Changed: Follow-up to natural-language updates (your call: lower the answer limit, remove the
20s cap, show the reason and estimated wait). The chat asks Groq for max_tokens 2,000 (other
providers keep 4,000; live answers and propose calls used at most 562). Chat calls now wait for
the limit inside the request while the 200s turn keeps a call's 65s; a longer wait keeps the
turn as an encrypted `PendingTurn` (migration 0008: question, messages and tool answers, drafts,
tokens, rounds) that the page resumes at the reset by htmx, leased so two tabs can't run it
twice, with Try now and Cancel. Only a wait past 15 minutes from the question (daily or monthly
limits) is an error. A new notice (`static/js/chat.js`, Alpine CSP) shows the reason ("Your Groq
plan allows 8,000 tokens a minute…") and a countdown, both for a waiting turn and for a wait
inside an open request (polls `/ai/chat/wait/<key>/`); polite live region. 2005 tests pass,
ruff clean, preflight OK. Live Groq: the co-op turn waited 18.8s and 26.1s in its request and
finished in 65s (it used to fail at 22.6s); with a short budget a paced call went pending for
30s and resumed. Browser check clean (desktop and mobile: countdown, resume by itself, waits in
open requests, no CSP or page errors).
Files: apps/ai/ (chat, gateway, ratelimits, routing, proposals, models, views, urls, migration
0008, tests incl. test_chat_waits.py), static/js/chat.js, static/css/app.css,
templates/ai/ (chat, partials/chat_panel), tests/test_cross_user_access.py, docs/
Next: AI eval (Milestone 4 task 5). In live runs the model sometimes asked for dates or a
label instead of proposing the co-op; the AI eval should cover that.

## 2026-10-25: AI eval
Changed: `apps/ai/evals/` (10 cases on a fixed today, 2026-10-25, with expected proposals,
scoring, offline `check_case`), `chat.dry_run` (a new chat's first turn exactly as `ask`, saving
nothing, sleeping through rate-limit waits), DEBUG-only `gateway.model_override`, and
`manage.py ai_eval --provider --model --email [--case] [--skip-model-check]` printing a line
per case with its problems and a score. The co-op case catches "asked instead of proposing".
2066 tests pass, ruff clean, preflight OK. Live Groq GPT-OSS 120B: 8/10 cases, proposals
10/11, fields 52/56, 51,892 tokens in over 21 calls in 313s. Fails: the bonus got kind "other"
not "one_off"; "Set my dining budget to $60 a week" asked for the exact category name (the
model doesn't see the category list until a propose call errors). The co-op passed after the
past-dates error corrected 2026 to 2027.
Files: apps/ai/evals/ (__init__.py, cases.json), apps/ai/management/commands/ai_eval.py,
apps/ai/chat.py, apps/ai/gateway.py, apps/ai/tests/test_eval.py, CLAUDE.md (eval command),
docs/
Next: Runway calculator (Milestone 4 task 6). Possible follow-up from the eval: tell the model
to try a category name (an unknown one comes back with the list) instead of asking, and say
when a one-time payment is kind one_off.

## 2026-10-25: Project skill live-ai-check
Changed: Added the `live-ai-check` project skill (you approved it after the AI eval): seed or reuse
the DEBUG dev user, turn AI on, run a real chat, proposal or suggestions turn (or `ai_eval`), read
LLMCallLog and report. Six AI tasks had each done this by hand.
Files: .claude/skills/live-ai-check/SKILL.md, docs/architecture.md
Next: Runway calculator (Milestone 4 task 6).

## 2026-10-25: Runway calculator
Changed: `planning/runway.py`: liquid savings (cash accounts less credit cards owed, valued
today; TFSA and non-registered as a second figure, FHSA/RRSP never), average spending over the
last 3/6/12 full months the transactions cover, and a 60-month projection from tomorrow with
planned income periods (gross after net pay) less that average; run-out day and months to one
decimal, with planned income, with none and counting investments. Runway page at
/planning/runway/ (Planning sidebar; the sidebar now marks only the longest match) and a
read-only `get_runway` chat tool (`prompt_data.runway`, totals only, in the leak tests). Key
choices logged in decisions.md (recurring expenses not added on top of trailing spending).
2090 tests pass, ruff clean, preflight OK. Browser check clean (desktop light, mobile dark, no
CSP or page errors, no page overflow). Live Groq GPT-OSS 120B: "how long will my savings last"
first quoted only the no-income figure; with the headline as the tool result's first key and a
prompt rule it now leads with the planned-income runway (28.6 months, then 6.9 with no income),
~3,500 tokens in per call, nothing unverified.
Files: apps/planning/ (runway.py, views, urls, tests/test_runway.py), templates/planning/
runway.html, apps/ai/ (chat, prompt_data, tests/test_chat.py), apps/core/navigation.py (+ test),
static/css/app.css, tests/leak/test_leaks.py, tests/test_cross_user_access.py, docs/
Next: Optional term mode (Milestone 4 task 7).

## 2026-10-25: Project skill add-chat-tool
Changed: Added the `add-chat-tool` project skill (you approved it after the runway task): the
steps used for `get_week_tightening` and `get_runway`, from the Python module and `prompt_data`
builder to the leak-test case, chat tests and a live check.
Files: .claude/skills/add-chat-tool/SKILL.md, docs/architecture.md
Next: Optional term mode (Milestone 4 task 7).

## 2026-10-26: Optional term mode
Changed: `UserSettings` (term_mode, one per user) with a Settings page at /settings/ (account
menu) and an audited toggle; `Term` (co-op/school, encrypted name, dates) and a nullable `term`
link on income periods and recurring expenses (migrations users 0003, planning 0003).
`planning/terms.py`: a term's plan counts every item paid in its dates (budgets prorated by day,
gross after net pay), from tomorrow when under way; savings at a school term's start come from
the runway projection, then the run-out day or end balance and a weekly allowance. Terms pages
at /planning/terms/ (list with the current or next school term first, co-op and school
templates that add linked pay, rent and tuition, detail month by month, edit, delete keeping
items); the sidebar's Terms item, the item forms' term field and the chat's `get_terms` tool
(`prompt_data.terms`, no names, in the leak tests) appear only with term mode on. Off hides
them; nothing changes in the plan. Key choices logged in decisions.md. 2149 tests pass, ruff
clean, preflight OK. Browser check clean (desktop light, mobile dark, no CSP or page errors, no
page overflow). Live Groq GPT-OSS 120B: "Will my co-op savings last through my winter school
term?" and "How much can I spend each week" both called get_terms and quoted its numbers (~2,880
tokens in per call); one run quoted a key name instead of amounts, so the tool description now
asks for amounts and dates; another wrote "$15 916.54" with a space, which the unverified check
flagged (as it should).
Files: apps/users/ (models, services, views, migration 0003, tests/test_settings.py),
apps/planning/ (models, terms.py, services, forms, views, urls, plan.py, migration 0003,
tests/test_terms.py, tests/test_term_views.py), apps/core/ (navigation, context_processors,
tests/test_layout.py), apps/ai/ (chat, prompt_data, tests/test_chat.py), templates/users/
settings.html, templates/planning/ (terms, term_*, partials, items), templates/base.html,
tests/leak/test_leaks.py, tests/test_cross_user_access.py, config/urls.py, docs/
Next: Milestone 4 is done. Milestone 5: Safe to spend today and rollover. Possible follow-ups:
move linked items when a term's dates change; a TuitionYear from a school template's tuition.

## 2026-10-26: Safe to spend today and rollover
Changed: Budgets get a rollover mode (none, carry forward, set aside for savings; migration
budgets 0002 with RolloverEntry). Carry forward carries leftover and overspend both ways,
never letting a period's amount go below $0; set aside tallies each closed period's leftover
as a reminder to move it yourself (nothing moves money; overspend absorbed). The daily
`settle_rollovers` cron job saves an entry per closed period; transaction signals mark a budget
when anything counted changes in a settled period (imports, Plaid sync, edits, deletes, undo),
and that period and every later one are recomputed (in memory for the pages at once, saved by
the next cron run). Safe to spend today (per budget in its own period, today included, never
below $0, plus a headline total) and the set-aside card are on /budgets/; the headline is on
the dashboard. The budget form has a Rollover field. Defaults applied without asking: mode none,
counting from the period it was turned on (no backdating), no cap on the carry, a mode or
period-length change resets the carry; plus my calls: a settled period keeps the amount it was
first settled with, a net refund counts as $0 spent, the headline counts a subcategory budget
only when its parent has none, per-day amounts round down. Chat access to safe to spend left
for later (not small: add-chat-tool needs a builder, leak case and a live check). 2166 tests
pass, ruff clean, preflight OK, migration forwards/back/forwards on a scratch database. Browser
check clean (budgets page desktop and mobile, dashboard, budget form; no CSP or page errors).
Files: apps/budgets/ (models, migrations/0002_rollover.py, rollover.py, signals.py, cron.py,
services, forms, views, apps.py, tests/test_rollover.py), apps/insights/views.py,
templates/budgets/ (overview.html, partials/safe_to_spend.html), templates/insights/
dashboard.html, docs/
Next: Sinking funds (Milestone 5 task 2), which may build on the set-aside tally. Possible
follow-up: a `get_safe_to_spend` chat tool.

## 2026-10-26: Sinking funds
Changed: `SinkingFund` and `FundAdjustment` (migration budgets 0003) with audited services and
pages at /budgets/funds/ (list with progress meters and status badges, add, detail, edit or
move the date, Add to fund, Take out, archive/restore, delete) and a Sinking funds sidebar
item. `budgets/funds.py` works out saved so far (linked account balance in CAD, shared by
target date, or starting amount + adjustments), repeating cycles, per month/week (rounded up,
from what the fund held when the month/week began), still needed this month and on
track/behind. The monthly plan has a Sinking funds line and cash-flow column that reduce left
over; safe to spend's headline (budgets page, dashboard) takes off what funds still need this
month per day left. Chat tool `get_sinking_funds` (no names; leak case, chat tests). Built to
your answers; my calls logged in decisions.md (shared-account split by date, month-start
basis, frequencies, surplus carries/shortfall doesn't, past one-off stops counting). 2218 tests
pass, ruff clean, preflight OK. Browser check clean (funds pages, plan, budgets, dashboard;
desktop light and mobile dark; no CSP or page errors, no overflow). Live Groq GPT-OSS 120B: three
questions all called get_sinking_funds (~2,350 tokens in on the first call, ~2,780 on the
second); one run quoted the even-path amount as saved, so the key is now
`should_have_saved_by_today_cad`, and a weekly total `to_put_by_this_week_cad` was added after
the model summed one itself; reruns quoted them correctly with nothing unverified.
Files: apps/budgets/ (models, migrations/0003_sinking_funds.py, funds.py, services, forms, views,
urls, rollover.py, tests/test_funds.py), apps/planning/ (plan.py, views.py), apps/ai/
(prompt_data, chat, tests/test_chat.py), apps/core/ (navigation, tests/test_layout.py),
templates/budgets/ (fund_*.html, partials/fund_*.html, partials/safe_to_spend.html),
templates/planning/plan.html, templates/insights/dashboard.html, tests/leak/test_leaks.py,
tests/test_cross_user_access.py, docs/
Next: Recurring expense detection and subscription audit (Milestone 5 task 3). Possible
follow-up: a `get_safe_to_spend` chat tool.

## 2026-10-26: Recurring expense detection and subscription audit
Changed: `planning/recurring.py` finds recurring charges in 13 months of expense rows per page
view (merchant key across accounts; weekly, every 2 weeks, monthly, every 3 months or yearly
spacing on the latest run; 3 charges, 2 yearly; ±10% or $2 of the median; USD in CAD; not when
stale, covered by a recurring expense or dismissed) and audits recurring expenses active today
(last charge, next payment, price change, "No charge lately"). New Recurring & subscriptions
page at /planning/recurring/ (headline "N subscriptions totaling $X/mo" + yearly + "N more
detected, not yet confirmed", Confirm with a Subscription tick, Dismiss, Offer again) and a
dashboard card. `RecurringDismissal` and `Frequency.QUARTERLY` (migration planning 0004),
services `confirm_detected`/`dismiss_detected`/`restore_dismissed`. Chat tool `get_subscriptions`
(merchants only from matching charges, processor name alone; leak case, chat tests). Built to
your answers; my calls logged in decisions.md (quarterly frequency, latest regular run, covering
rule, price change in native currency, "N more" counts pre-flagged ones, no-charge-lately from
the start date, active items only, Offer again, no typed labels to the chat). 2272 tests pass,
ruff clean, preflight OK, migration forwards/back/forwards on a scratch database. Browser check
clean (recurring page with confirm, dismiss and restore, dashboard; desktop light and mobile
dark; no CSP or page errors, no overflow). Live Groq GPT-OSS 120B: two questions both called
get_subscriptions and quoted its totals, price rise and unconfirmed charges, nothing unverified
(~2,520 tokens in on the first call, ~3,000 on the second; the new tool adds ~170 to every call).
Files: apps/planning/ (models, migrations/0004_recurring_detection.py, recurring.py, schedule.py,
services, views, urls, tests/test_recurring.py), apps/insights/views.py, apps/ai/ (prompt_data,
chat, tests/test_chat.py), apps/core/ (navigation, tests/test_layout.py), templates/planning/
(recurring.html, recurring_restore.html, partials/), templates/insights/dashboard.html,
static/css/app.css, tests/leak/test_leaks.py, tests/test_cross_user_access.py, docs/
Next: Contribution room tracker (Milestone 5 task 4). Possible follow-up: a `get_safe_to_spend`
chat tool.

## 2026-10-26: Project skill browser-check updated
Changed: `browser-check` now looks up the Chromium path under /opt/pw-browsers (it had moved from
chromium-1194 to chromium-1243/chrome-linux64) and warns that `runserver --noreload` serves an
edited template's old version until the server restarts. You approved it after the recurring
expenses task.
Files: .claude/skills/browser-check/SKILL.md
Next: Contribution room tracker (Milestone 5 task 4).

## 2026-10-26: Contribution room tracker
Changed: `Transaction.registered_flow` (contribution/withdrawal/none, derived on save for TFSA,
FHSA and RRSP rows unless the user picked it; migration transactions 0006 backfills),
`ContributionRoom` (planning 0005) and FHSA settings on `UserSettings` (users 0004).
`planning/contributions.py` pools each type's accounts and Plaid investment rows, converts USD
at the contribution-date rate, and gives each year's room (CRA's figure, else a labelled
estimate: TFSA from the yearly limits table, FHSA with carryforward and the $40,000 cap, RRSP
a minimum on the 61st-day NOA period), what's left and warnings (TFSA/FHSA any excess, RRSP
past $2,000 with a softer notice, under $500 left). Contribution room page at
/planning/contributions/ (enter, edit, delete CRA's figure), FHSA details at /settings/fhsa/,
a dashboard card only with a warning, a note on registered account pages, and a per-transaction
"Contribution room" picker at /transactions/<pk>/room/. Chat tool `get_contribution_room`
(leak case, chat tests). Built to your answers; my calls logged in decisions.md (flow derived
on save, model in planning, Plaid coverage rule, TFSA needs one entered year, FHSA excess and
earlier contributions, this year's warnings only, chat tool's year). 2322 tests pass, ruff
clean, preflight OK, backfill checked on a scratch database. Browser check clean (room page,
room form, FHSA details, settings, dashboard, transactions, account page, flow page; desktop
light and mobile dark; no CSP or page errors, no overflow). Live Groq GPT-OSS 120B: "How much
TFSA room do I have left?" and "Have I overcontributed to my RRSP?" both called
get_contribution_room and quoted its numbers, nothing unverified (~2,580 tokens in on the first
call, ~2,940 on the second; the tool adds ~60 to every call).
Files: apps/transactions/ (models, services, forms, views, urls, migration 0006,
tests/test_registered_flow.py), apps/planning/ (models, contributions.py,
contribution_limits.py, forms, services, views, urls, migration 0005,
tests/test_contributions.py), apps/users/ (models, services, views, migration 0004),
apps/banking/ (services, views), apps/insights/views.py, apps/ai/ (chat, prompt_data,
tests/test_chat.py), apps/core/ (navigation, money filter), templates/, static/css/app.css,
tests/leak/test_leaks.py, tests/test_cross_user_access.py, config/urls.py, docs/
Next: Goal planning (Milestone 5 task 5). Possible follow-ups: a `get_safe_to_spend` chat tool;
FHSA's 15-year participation limit and RRSP-to-FHSA transfers aren't modelled.

## 2026-10-26: Goal planning
Changed: Built to your answers. A savings goal is a `SinkingFund` with `kind` goal (migration
budgets 0004, default fund), one-off only, sharing the funds' maths, shared-account split,
Add/Take out and detail page; Goals page at /planning/goals/ (Planning sidebar), Sinking funds
lists funds only. Plan: a "Goals" line and cash-flow column off left over; safe to spend takes
off funds and goals together. Chat: `get_sinking_funds` became `get_goals_and_funds` (kinds,
opaque `goal_ref`, no names); propose tools `add_goal` (name scanner-checked) and `update_goal`
(by `goal_ref`, checked as the user's own active goal; the model's summary carries the ref,
not the name), both in bundles with per month/week previews and the `plan.compare` effect. AI
eval: 11th case (a $10k car goal). My calls logged in decisions.md (letter-only keyed ref,
model_summary, past-date and once-per-bundle checks, `starting_amount` argument, no
update_goal eval case). Also pinned start dates in three budget tests that broke when the
clock reached Monday 26 October. 2357 tests pass, ruff clean, preflight OK, migration forwards/
back/forwards on a scratch database. Browser check clean (goals list, goal detail, add goal,
add to goal, sinking funds, plan, budgets, dashboard; desktop light and mobile dark; no CSP or
page errors, no overflow). Live Groq GPT-OSS 120B: "How are my savings goals doing?" quoted
get_goals_and_funds; "$5,000 emergency fund by June" proposed add_goal (Jun 30, $555.56/month);
"push my $10,000 goal to December 2027" read the ref then proposed update_goal ($600/month),
nothing unverified (~2,930 tokens in on the first call, ~350 more than before from the two new
tool schemas).
Files: apps/budgets/ (models, migrations/0004_fund_kind.py, funds, forms, views, urls,
goal_urls.py, rollover, tests/test_goals.py), apps/planning/plan.py, apps/ai/ (proposals,
prompt_data, chat, forms, evals/, tests/test_goal_proposals.py, test_chat, test_proposals,
test_eval), apps/core/navigation.py, config/urls.py, templates/budgets/, templates/planning/
plan.html, templates/insights/dashboard.html, tests/leak/test_leaks.py,
tests/test_cross_user_access.py, docs/
Next: Scenario simulator (Milestone 5 task 6).

## 2026-10-28: Scenario simulator
Changed: Built to your answers. `planning/scenarios.py` simulates up to 8 levers (set/cut a
category, a habit with the average purchase as default cost, add/cancel a recurring expense, a
one-off, add income, change/stop one or all income from/until a date) over the next 3, 6 or 12
full months, against recent spending (3-month trailing average) and the monthly plan
(`plan.compare`, new `start=`), side by side with a month-by-month table and totals. Scenarios
page at /planning/scenarios/ (Planning sidebar; GET form, Alpine shows each change's fields).
Chat tool `get_scenario` (named for the get_/find_ guard) checks its changes with the page's
form and links to the page with the inputs prefilled; the link sits in tools_used, never sent
to the model. Leak case and tool calls added. My calls logged in decisions.md. 2400+ tests pass,
ruff clean, preflight OK, no migration. Browser check clean (empty, result and error pages, plan,
chat; desktop light and mobile dark; no CSP or page errors, no overflow; field toggling works).
Live Groq GPT-OSS 120B: "eat out 3 times a week" first asked for a cost (prompt line added),
then called get_scenario and quoted -1,018.50 / -1,900.50 (written "1 018.50", so the
unverified check flagged it); "cut groceries 20% and a $900 laptop" and "out of work Feb-Mar"
quoted the tool's numbers with nothing unverified. The tool schema adds ~450 tokens to every
chat call (~3,800-4,500 tokens in per call on the dev data). No more live runs (time limit).
Files: apps/planning/ (scenarios.py, plan.py, forms.py, views.py, urls.py,
tests/test_scenarios.py), apps/ai/ (chat.py, prompt_data.py, models.py comment,
tests/test_scenario_tool.py), apps/core/navigation.py, templates/planning/scenarios.html,
templates/planning/partials/change.html, templates/ai/partials/chat_panel.html,
static/js/scenarios.js, tests/leak/test_leaks.py, tests/test_cross_user_access.py,
apps/core/tests/test_layout.py, docs/
Next: Remaining graphs (Milestone 5 task 7). Possible follow-up: models sometimes format amounts
with a space as thousands separator, which the unverified-numbers check flags.

## 2026-10-28: Remaining graphs
Changed: Built to your answers. New Trends page (/trends/, Overview) with month over month
(horizontal bars, change and %), week over week (12 Monday weeks, average of full weeks), savings
rate (12 months, gaps with no income), top 10 merchants (purchases, linked transactions), a
spending calendar (HTML table, shades by rank so rent doesn't wash it out, dots for dining,
outlined no-spend days) with no-spend and dining-out stats, and the month-end projection (spent +
recurring still due + 3-month everyday pace, against the plan; dashed line, planned line). The
dashboard gets a projection card for this month. Five read-only chart endpoints, string amounts,
cross-user exemptions, `--heat-*` tokens with contrast tests. 2,465 tests pass, ruff clean,
preflight OK, no migration. Browser check clean (this, past and future month, dashboard; desktop
light and mobile dark; every chart drew, no CSP or page errors, no overflow).
Files: apps/insights/ (trends.py, serializers.py, views.py, urls.py, tests/test_trends.py,
tests/test_trends_views.py), config/urls.py, apps/core/navigation.py, templates/insights/
(trends.html, dashboard.html, partials/), static/js/charts.js, static/css/app.css,
tests/test_design.py, tests/test_cross_user_access.py, apps/core/tests/test_layout.py, docs/
Next: Proactive insights and weekly check-ins (Milestone 5 task 8).

## 2026-10-28: Proactive insights and weekly check-ins
Changed: Built to your answers. Eight rule-based insight cards computed per page load
(`insights/cards.py`; only dismissals stored as `InsightCard`), the top 3 on the dashboard with
"See all", and a new Insights page (Overview) with every card and the check-in history. A
`weekly_checkin` cron job writes the check-in for the Monday-Sunday week just ended
(`insights/checkins.py`, `UserSettings.last_checkin_date`): Python numbers, template text, or AI
prose through the gateway's `summaries` task from category-level figures only
(`prompt_data.checkin`, added to the leak tests), falling back to the template on any error,
rate limit (never waited for), scanner hit or unverified number. Check-in pages (read marks it
read, dismiss from the dashboard, delete). Migrations insights 0001 and users 0005 (Django
needs one per app). 2,532 tests pass, ruff clean, preflight OK. Browser check clean (dashboard,
Insights, check-in, read and delete pages; desktop light and mobile dark; htmx dismiss removed
the card; no CSP or page errors, no overflow). Live Groq GPT-OSS 120B: the check-in prose quoted
only the app's numbers and was accepted first time (~760 tokens in, ~250 out, 2.5s).
Files: apps/insights/ (models.py, cards.py, checkins.py, cron.py, apps.py, views.py, urls.py,
trends.py, migrations/, tests/), apps/users/ (models.py, services.py, migrations/0005),
apps/ai/prompt_data.py, apps/core/navigation.py, templates/insights/, static/css/app.css,
tests/leak/test_leaks.py, tests/test_cross_user_access.py, apps/core/tests/test_layout.py, docs/
Next: Monthly summary (Milestone 5 task 9): it can reuse CheckIn (kind monthly), the template
and AI-text path and the cron pattern.

## 2026-10-28: Monthly summary
Changed: Built to your answers (recommended contents, backfill, a separate section). New
`insights/summaries.py`: the `monthly_summary` cron job writes a summary for each month due,
oldest first, backfilling up to 12 months from the first transaction, tracked by
`UserSettings.last_summary_date` (resumable when the run's 90s share ends). Each summary has
Python numbers (spending vs last month and the 3-month average, income and savings rate, net
worth, categories up and down, budgets, no-spend days, goals and funds, recurring charges,
room warnings, next month's bills) and template text with What changed / What went well /
What to watch, or AI prose (names stripped, `prompt_data.monthly_summary`, in the leak tests)
through the check-ins' shared `write_prose`; one fallback ends AI for the rest of the run.
Stored as CheckIn kind monthly: Insights page section, summary detail, dashboard notice (a
summary beats a check-in). Migration users 0006. 2,568 tests pass, ruff clean, preflight OK.
Browser check clean (dashboard, Insights, summary, read and delete pages; desktop light and
mobile dark; no CSP or page errors, no overflow). Live Groq GPT-OSS 120B: the prose quoted only
the app's numbers and was accepted first time (795 tokens in, 189 out, 2.2s).
Files: apps/insights/ (summaries.py, checkins.py, cron.py, models.py, views.py,
tests/test_summaries.py, tests/test_checkin_views.py), apps/users/ (models.py, services.py,
migrations/0006), apps/ai/prompt_data.py, templates/insights/ (insights.html, checkin_detail.html,
checkin_confirm_*.html, partials/checkin_notice.html, checkin_numbers.html,
summary_numbers.html), tests/leak/test_leaks.py, docs/
Next: Milestone 5 is done. Milestone 6 task 1: Vercel deploy.


## 2026-10-28: Vercel deploy (code done, first deploy waits on your setup)
Changed: Built to your answers (a `production` branch, Brevo, vercel.com allowed) and checked
against Vercel's July 2026 docs. vercel.json: iad1, only the `production` branch deploys, the
WSGI function at 300s with tests and docs left out, the daily cron `0 10 * * *` at /cron/daily/.
Zero-config Django (Vercel finds manage.py and runs collectstatic), plus a pyproject build hook,
`scripts/vercel_build.py`: migrate + createcachetable on DIRECT_DATABASE_URL on production builds
only, and any failure fails the build. production.py: DatabaseCache and Postgres
`sslmode=require`; Brevo EMAIL_URL format. X-Real-IP confirmed from Vercel's docs. New tests
cover vercel.json vs the app, the build script (including a real run on scratch SQLite), the
cache/Neon/Brevo settings, and /cron/daily/ answering 401 without the secret under production
settings (200 with it). CLAUDE.md now has the deploy command. 2,584 tests pass, ruff clean,
preflight OK, `check --deploy` clean. Roadmap not ticked: the first live deploy needs the
setup steps in architecture.md (Deploy): Neon, Brevo, fresh secrets, Vercel project and its
production branch, then creating the `production` branch.
Files: vercel.json, scripts/vercel_build.py, pyproject.toml, config/settings/production.py,
tests/test_vercel.py, tests/test_production_settings.py, CLAUDE.md, docs/
Next: your one-time setup, then a /ship to the `production` branch, then tick the task.
Milestone 6 task 2 (data export and delete) can start before that.

## 2026-10-30: Vercel first deploy: empty build venv fixed
Changed: The first production builds failed (DIRECT_DATABASE_URL unset on a `main` build, then
`No module named 'django'`). Cause of the second: Vercel installs from pyproject.toml, which had
no `[project]` dependencies. Added them, mirroring requirements.txt, with a test that keeps the
two equal; verified by a clean `uv sync` and imports. Neon project `budgeting-app` (AWS us-east-1,
Postgres only) exists; its hosts can't be reached from cloud sessions, so the first Vercel build
is the first real connection. Brevo, Neon and DB_CONNECTION_STRING variables are documented.
Hosts: copiamoney.vercel.app (copiafinance redirects to it). Roadmap not ticked: no successful
live deploy yet. 2,585 tests pass, ruff clean, preflight OK, `check --deploy` clean.
Files: pyproject.toml, tests/test_vercel.py, docs/
Next: redeploy `production` from this fix and check the build log for migrate and
createcachetable, a sign-up email, and the cron's host header.

## 2026-10-30: Allow a deployment's own Vercel URL
Changed: The first deploy works on copiamoney.vercel.app and copiafinance.vercel.app (a Vercel
redirect), but a per-deployment URL answered 400. `production.py` now adds `VERCEL_URL` (that
deployment's own hostname) to `ALLOWED_HOSTS` and the CSRF trusted origins; test added. 2,586 tests
pass, ruff clean. Roadmap not ticked: still to confirm migrations ran on Neon, a sign-up email
arrives and the cron's first run (10:00 UTC) isn't rejected.
Files: config/settings/production.py, tests/test_production_settings.py, docs/
Next: your checks above, then tick the Vercel deploy task and rotate the Brevo SMTP key.

## 2026-10-30: First live deploy works; admin invites and branded emails
Changed: The deploy is live on copiamoney.vercel.app: Neon has all 88 migrations, the first invite
was created over Neon's HTTPS SQL endpoint, the sign-up worked and Brevo delivered the
confirmation email. Made the emails look professional: branded HTML layouts (light and dark) and
text parts for confirmation, password reset, account notices and 2FA notices, named "Copia" with no
subject prefix. Superusers can now create invites in the admin ("Add invite", the link shown once,
1 to 30 days). Checked the rendered emails in Chromium in both colour schemes. Making the first
account staff was blocked in this session, so it is a one-line SQL for you. Roadmap not ticked:
the daily cron's first run (10:00 UTC) and the 2FA setup are still to confirm.
Files: apps/users/ (admin.py, adapters.py, tests/test_emails.py, tests/test_invites.py),
templates/account/email/, templates/mfa/email/, templates/admin/users/invite/, config/settings/base.py, docs/
Next: promote your account, push `production`, then confirm the cron and rotate the Brevo key.

## 2026-10-30: Vercel deploy live and verified
Changed: The app is live on copiamoney.vercel.app (copiafinance redirects). Verified: migrations on
Neon (88), invite from the admin, sign-up, the Brevo confirmation email, branded emails and the
admin "Add invite" page. A second sign-up's email was rejected by Brevo because
DEFAULT_FROM_EMAIL had been set to the brevosend.com address (my wrong advice); it now uses the
verified Gmail sender with the display name `Copia <...>` and the email arrives. Django can't see
that rejection (Brevo accepts the message, then rejects it), so Brevo's Transactional logs are the
place to look. Roadmap ticked. Still to confirm: the daily cron's first run (10:00 UTC, host and
secret) and 2FA setup. Brevo SMTP key still to rotate (it appeared in a build log and in chat).
Files: docs/
Next: Milestone 6 task 2, data export and delete (then moving your local data into Neon).

## 2026-10-31: Plan feature: investment holdings without Plaid
Changed: Investigated why the CIBC TFSA shows a balance but no holdings: Plaid returns it as an
investment account, but CIBC's institution products have no `investments`, so holdings answer
`PRODUCTS_NOT_SUPPORTED`, which the sync hides. Planned four tasks (holdings status, TFSA
contribution check, manual holdings, CIBC holdings import) under Milestone 7 and logged the
decision. No application code.
Files: docs/features/investment-holdings-without-plaid.md, docs/roadmap.md, docs/decisions.md, docs/progress.md
Next: /build starts with the holdings status task. The CIBC import needs a fake-data sample of a CIBC holdings or activity export from you.

## 2026-10-31: Holdings status
Changed: Added `PlaidItem.holdings_status` (unknown, ok, unavailable), set by the investments sync:
ok after a holdings read, unavailable when the item has no investments product or Plaid answers
PRODUCTS_NOT_SUPPORTED or ADDITIONAL_CONSENT_REQUIRED (the CIBC TFSA). The account page now says
"CIBC doesn't share holdings through Plaid, so only this account's balance is available" instead of
an empty state; holdings that exist are still shown. Migration 0006 (additive, default unknown),
tests for the sync and the page. 2,628 tests pass, ruff clean, preflight OK, checked in Chromium
with no CSP or console errors. No architectural choice beyond the field.
Files: apps/plaid_sync/models.py, investments.py, migrations/0006_holdings_status.py,
apps/banking/views.py, templates/banking/account_detail.html, tests, docs/
Next: TFSA contribution room check for accounts without Plaid investment activity (Milestone 7).
Existing items stay unknown until their next sync.

## 2026-11-11: Token use: hook trimmed, docs read by index
Changed: The SessionStart hook now prints the last 25 lines of progress and only open roadmap
tasks (about 4 KB, was about 18 KB). Added `scripts/docs_index.sh` (line-numbered index of
architecture.md and decisions.md, optional keyword) and changed CLAUDE.md's Memory rule to read
those two docs by section. The build skill still says to read architecture.md; CLAUDE.md wins and
the framework skill is untouched. Compared your framework repo with .claude/ (same apart from
~/.claude paths) and tried Graphify on a scratch copy (no changes to the project); the findings
are in decisions.md. Also fixed five budget summary tests that broke when the date passed 31
October (budgets defaulted to starting today); they now set `start_date`. No roadmap task.
Files: .claude/settings.json, CLAUDE.md, scripts/docs_index.sh, tests/test_docs_index.py,
apps/budgets/tests/test_summary.py, docs/
Next: Milestone 7 task 2, the TFSA contribution room check.

## 2026-11-11: Graphify wired in as dev tooling
Changed: Pinned `graphifyy` in requirements-dev.txt; the SessionStart hook rebuilds the gitignored
`graphify-out/` (13 s cold, under 1 s cached, no LLM) and PreToolUse hooks nudge before searches
and reads, all through `$CLAUDE_PROJECT_DIR/.venv/bin/graphify` and silent if it is missing. Added
a "Code graph" section to CLAUDE.md and `.graphifyignore`. Nothing to run by hand: a fresh cloud
session installs, builds and nudges on its own. Measured the benefit: modest, so the decision says
to review it after a few sessions. Tests check the hooks stay portable and failure-proof.
Files: .claude/settings.json, CLAUDE.md, requirements-dev.txt, .gitignore, .graphifyignore,
tests/test_claude_hooks.py, docs/
Next: Milestone 7 task 2, the TFSA contribution room check.

## 2026-11-11: Data export and delete
Changed: Built to your answers (account and all data, an anonymous record, CSV per kind). New Your
data page
(/settings/data/, linked from Settings). Export: a streamed zip, one CSV per owned model
(44 files), decrypted, with a README and profile; never keys, tokens, password or 2FA secrets
(a guard test fails on a new credential-named field); formula-safe cells; audited. Delete:
password, plus an authenticator or recovery code when 2FA is on (5 tries per 15 minutes); Plaid
items revoked first, and Plaid unreachable deletes nothing; then keys, the user and every owned
row, lockout records and sessions; one `AccountDeletion` row stays (time and counts only).
Migration users 0007. 2,659 tests pass, ruff clean, preflight OK. Browser check clean (settings, Your
data, delete page, a real download, wrong password, delete; desktop light and mobile dark).
Files: apps/users/ (export.py, deletion.py, forms.py, views.py, models.py, migrations/0007,
tests/test_export.py, tests/test_deletion.py), config/ (urls.py, settings/base.py),
templates/users/ (data.html, account_confirm_delete.html, settings.html),
tests/test_cross_user_access.py, docs/
Next: Milestone 6 task 3: audit log viewer.

## 2026-11-11: Audit log viewer
Changed: New Change log page at /settings/changes/ (linked from Settings and Your data): your own
audit events newest first, 50 a page, badged You, AI or Automatic, each with its values (before
and after for an edit; encrypted fields only say they changed) and, for an AI change, a link to
the proposal you confirmed. Filters: who, kind of change, kind of thing, date range. Read-only, no
model or migration. Plan choices (auto-continue, logged in decisions.md): one page under
Settings, values shown as stored, no links to the changed rows. Also fixed the Settings page's
title block, which had swallowed a copy of the Your data card. 2,674 tests pass, ruff clean,
preflight OK. Browser check clean (settings, Your data, the log, filter, proposal link, paging;
desktop light and mobile dark).
Files: apps/core/ (audit_log.py, forms.py, views.py, tests/test_audit_log.py), config/urls.py,
templates/core/audit_log.html, templates/users/ (settings.html, data.html), static/css/app.css,
tests/test_cross_user_access.py, docs/
Next: Milestone 6 task 4: Plaid setup guide and friend onboarding.

## 2026-11-11: Plaid setup guide and friend onboarding
Changed: Invite links now open a page with the privacy note before signup (one server key, what's
encrypted and what isn't, that the operator could technically read data and keys, what the AI
sees, export and delete); the same note is public at /privacy/ and linked from signup, Settings
and Your data. New getting-started checklist on the dashboard (accounts, transactions, income,
budget; two-factor and AI optional), gone once the four core steps are done or hidden (Settings
brings it back). New Plaid setup guide at /plaid/guide/ (Sandbox, Trial plan and its 10-bank
limit, rotating keys) with 4 screenshot placeholders. Plan choices (auto-continue, logged in
decisions.md): invites still come from the admin (no invite page for every user), no stored
consent, checklist computed from data. Migration users 0008. 2,694 tests pass, ruff clean,
preflight OK. Browser check clean (invite, signup, privacy, guide, dashboard, settings, hide and
show; desktop light and mobile dark).
Files: apps/users/ (onboarding.py, views.py, services.py, models.py, migrations/0008,
tests/test_onboarding.py, tests/test_invites.py), apps/plaid_sync/ (views.py, urls.py,
tests/test_guide.py), apps/insights/views.py, config/urls.py, templates/users/ (privacy.html,
invite_welcome.html, partials/, settings.html, data.html), templates/plaid_sync/guide.html,
templates/account/signup.html, templates/insights/dashboard.html, static/css/app.css,
tests/test_cross_user_access.py, docs/
Next: Milestone 6 task 5: hardening pass. Yours: the privacy note's wording and the guide's Plaid
dashboard steps were written without you (the Plaid steps from memory, unverified); read both,
and add the 4 screenshots.


## 2026-11-11: Hardening pass
Changed: Rate limits through allauth's limiter (`core/ratelimit.py`, rates in
`ACCOUNT_RATE_LIMITS`): uploads 60/min and 300/h per user, exports 10/h per user, Plaid webhooks
120/min per IP before anything is read, cron runs 6/h (requests without the secret stay a bare
401 and aren't counted). Error pages (404, 403, 400, CSRF, 429 on the base layout; a standalone
500 that keeps the theme). `Cache-Control: no-store` on every page and JSON answer. Production
now logs to stderr (it logged nothing for a crash before) without exception messages or request
paths. CSP and header review: nothing loosened, nothing missing that Django sets; `SECURE_CSP`
unchanged. Log review: our own lines carry IDs, counts and job names only; axes's failed
sign-in line has the email, address, browser and path. Plan choices (auto-continue, logged in
decisions.md): limits far above real use, cron limit on runs only, safe tracebacks. /ship dry
run (nothing deployed): preflight OK, 2,724 tests pass, ruff clean, `check --deploy` clean with
stand-in production values (this session has no production variables), cron rejection tests
pass with production settings, collectstatic and the Vercel build script tests pass, project
skills name no missing files. Not run: /ship's full code review since the last release (there
is no release tag yet). Browser check clean (all six error pages signed out and in; desktop
light and mobile dark).
Files: apps/core/ (ratelimit.py, logs.py, middleware.py, views.py, tests/test_hardening.py),
apps/imports/views.py, apps/plaid_sync/views.py, apps/users/views.py, config/ (urls.py,
settings/base.py, settings/production.py), templates/ (400, 403, 403_csrf, 404, 429, 500),
tests/ (test_production_settings.py, testapp/), docs/
Next: Milestone 6 is done; the first real /ship is yours to start. Open questions: add a
Permissions-Policy header (everywhere but the Plaid Link pages, after a Sandbox Link check)?
Keep the email in axes's failed sign-in log lines? `__Host-` cookie names (signs everyone out
once)? merge-task's gotcha about Vercel deploying from main is out of date (it deploys only
`production`). Still yours: the privacy note's wording, the Plaid guide's steps and 4 screenshots.

## 2026-11-11: Project skills updated (browser-check, merge-task)
Changed: Your answers to the hardening questions. `browser-check` now covers error pages
(scratch DEBUG-off settings, routes that raise each error, what to check). `merge-task` no
longer says Vercel deploys from main (only `production` deploys) and gained three lessons from
this milestone: main moves under you, never pipe `git merge`, push after the final sync.
Logged: failed sign-in logs keep the email; `__Host-` cookies not adopted (no measurable gain).
Files: .claude/skills/browser-check/SKILL.md, .claude/skills/merge-task/SKILL.md, docs/
Next: the first real /ship is yours to start. Open: Permissions-Policy header (your call after
the explanation). Still yours: the privacy note's wording, the Plaid guide's steps and 4
screenshots.

## 2026-11-11: Permissions-Policy header
Changed: Your yes. `core.middleware.PermissionsPolicyMiddleware` sends `Permissions-Policy` on
every answer, turning off 15 browser features the app never uses; the Plaid Link and Reconnect
pages get none, so Link is exactly as before. Browser check clean on 7 pages (Chromium warned
about `bluetooth`, so it was dropped). Not done: a real Sandbox Link run, because Plaid's CDN
is blocked from cloud sessions; link a Sandbox bank once after the deploy. Your privacy note,
guide steps and screenshots are now tasks under "Your to-dos" in the roadmap.
Files: apps/core/middleware.py, apps/core/tests/test_hardening.py, config/settings/base.py, docs/
Next: /ship.

## 2026-11-11: /ship review fixes
Changed: The release review found nothing critical or high; you chose to fix the medium and
three lows. Production logs at WARNING by default with only our code and Django at INFO, so the
AI SDKs' request URLs (a Cloudflare one holds the account ID) never reach Vercel's logs. The
delete page checks Plaid is reachable before spending a 2FA code, and says to use a fresh code
if Plaid drops mid-delete. Account delete also removes the admin's history about the user. A
failed export is logged safely and left as a broken zip. Nits not fixed (your call): a
docstring pointing at a missing test file, `rollover_entrys.csv`, the invite code staying in
the address bar.
Files: config/settings/production.py, apps/users/ (deletion.py, forms.py, views.py, export.py,
tests/test_deletion.py, tests/test_export.py), tests/test_production_settings.py, docs/
Next: /ship continues: full test suite and production build, tag, then deploy after you say so.

## 2026-11-11: Release v1.0 (first tagged release)
Changed: /ship of everything since the `production` branch was last pushed (13 commits): data
export and delete, the change log, the Plaid setup guide and friend onboarding (privacy note,
getting-started checklist), the hardening pass (rate limits, error pages, no-store, safe
production logs), the Permissions-Policy header, the release review fixes, and the holdings
status work from main. Review: nothing critical or high; the medium (library request URLs in
logs) and three lows were fixed (PR 77). Checks: preflight OK, 2,732 tests pass, ruff clean,
`check --deploy` clean (stand-in production values), CRON_SECRET rejection tests pass with
production settings, collectstatic and Vercel build tests pass, no missing migrations. Project
skills: every file they point at exists. No README to update. Migrations that run in the
build: plaid_sync 0006, users 0007 and 0008.
Files: docs/progress.md
Next: after the deploy, link one Plaid Sandbox bank (Link carries no Permissions-Policy, but
it wasn't tried end to end) and download one export to confirm Vercel streams it. Your
to-dos: the privacy note, the Plaid guide steps and its 4 screenshots.

## 2026-11-12: Plan feature: one-off expenses in forecasts
Changed: Planned from your brainstorm and answers (auto-detect with your overrides, trips by
date, forecasts only with a per-page switch). Mapped every forecast that averages spending: two
shared row helpers (`charts.income_vs_expenses`, `trends.expense_rows`) plus the inline queries in
`scenarios.category_stats` and `tighten.week`. Spec in docs/features/one-off-expenses.md; four
tasks in a new Milestone 8; decision logged. No application code.
Files: docs/features/one-off-expenses.md, docs/roadmap.md, docs/decisions.md, docs/progress.md
Next: Milestone 8 task 1: one-off detection and marking.

## 2026-11-12: Plan feature: AI-first data entry and guided setup
Changed: Planned from your brainstorm and answers (add, change, end and delete after confirm;
setup topic by topic; AI first with the tabs kept). Mapped today's 5 propose tools, the chat's
limits (5 calls per message, 200 s, PendingTurn) and what's missing (no refs beyond goals, no read
tools for plan items or categories, no conversation kind). Architecture: kinds package, opaque
refs, toolsets picked in Python with a 6,500-token budget test for Groq's free tier, a setup chat
with stored topics. Spec in docs/features/ai-first-setup.md, ten tasks in a new Milestone 9 (trip
tools after Milestone 8). Two decisions logged; the first supersedes the "no deletes" parts of
earlier AI decisions, as you chose. No application code.
Files: docs/features/ai-first-setup.md, docs/roadmap.md, docs/decisions.md, docs/progress.md
Next: Milestone 8 (one-off expenses) is first in the roadmap; Milestone 9 starts after it, or
sooner if you say so (only its trip task depends on Milestone 8).

## 2026-11-12: One-off detection and marking (Milestone 8 task 1)
Changed: `Transaction.one_off` (auto/yes/no, default auto, no backfill) and
`transactions/oneoffs.py`: $250 CAD and 3x the 12-month median of the row's top-level category
(all expenses under 5 purchases or uncategorized), recurring merchants (plan or detected, not
dismissed) never, the user's choice always wins; reasons, totals and months. The choice is on
both transaction forms (optional in posts) and its own page; the list badge, the detail line and
the One-off spending page (Transactions → One-off spending) with Unmark, Mark one-off and Back to
automatic. Key choices: Unmark sets "never" (automatic would mark it again); the median leaves
out the row itself but counts same-day rows; no history means not one-off. Browser check clean.
Files: apps/transactions/{models,oneoffs,forms,services,views,urls}.py, migration 0007,
templates/transactions/{one_off_list,transaction_one_off}.html, tests/test_oneoffs.py
Next: Milestone 8 task 2: Trips.

## 2026-11-12: Trips (Milestone 8 task 2)
Changed: `planning.Trip` (name encrypted, first and last day included, at most 90 days) with
audited services, migration 0006 and Planning → Trips (list with what each trip leaves out, add,
edit, delete). `oneoffs.py` gains the TRIP reason ("In trip: <name>", badge "trip"): every
expense in a trip's dates of any size, except recurring bills; the user's yes/no still wins.
`Totals` now has `trips` and `others`; `trip_totals(trip)`. The One-off spending page has a Trips
card. Key choices: a trip beats the large-purchase reason; overlapping trips are allowed (a
shared day goes to the earlier trip); a user-marked row inside a trip still counts in that trip's
total; deleting a trip puts its rows back on the automatic rule. Cross-user cases added. Browser
check clean.
Files: apps/planning/{models,services,forms,views,urls}.py, migration 0006,
apps/transactions/{oneoffs,views}.py, apps/core/navigation.py, templates/planning/trip*.html,
templates/transactions/one_off_list.html, apps/planning/tests/test_trips.py
Next: Milestone 8 task 3: forecasts leave one-offs out.

## 2026-11-12: Forecasts leave one-offs out (Milestone 8 task 3)
Changed: `charts.income_vs_expenses`, `trends.expense_rows` and `scenarios.category_stats` take
an optional `exclude` (ids); only forecasts pass it, so charts and actual totals are unchanged.
The runway, terms, scenarios and the projection's pace leave one-offs out by default and carry a
`LeftOut` (amount, "Montreal trip, 1 large purchase"); `?one_offs=include` counts them back in.
One notice partial on Runway, Terms, a term, Scenarios, Trends and the dashboard. Key choices:
the amount covers only the months actually averaged; the AI's runway, scenario and terms tools
still count one-offs (`include_one_offs=True`) until task 4 adds the amount to what they return;
check-ins and cards get the projection without one-offs already (same number as the dashboard);
two older tests' data had a purchase that is now a one-off (fixture marks it never / test
includes). Browser check clean (no CSP or page errors, switch round-trips on all five pages).
Files: apps/transactions/oneoffs.py, apps/insights/{charts,trends,views}.py,
apps/planning/{runway,terms,scenarios,views}.py, apps/ai/prompt_data.py,
templates/transactions/partials/one_off_notice.html, runway/terms/term_detail/scenarios/trends
templates, projection_summary.html, apps/transactions/tests/test_oneoff_forecasts.py
Next: Milestone 8 task 4: averages in check-ins, summaries, tighten and the AI.

## 2026-11-12: Averages leave one-offs out (Milestone 8 task 4)
Changed: The check-in's 12-week and the summary's 3-month averages and tighten's usual week
leave one-offs out (the week's or month's own spending stays actual) and say the amount in their
text; the check-in's projection line and the projection card note what the pace leaves out. The
AI profile's averages and the runway, scenario, terms, tighten and income-expenses tools leave
them out by default, take `include_one_offs` and report `{amount_cad, made_up_of}`; Trip joins
the profile fingerprint; the leak tests plant a trip named with canaries. Key choices: stored
check-ins and summaries say "1 trip" (the numbers reach the AI), never the name; tighten notes
only one-offs in capped categories; income-expenses months stay actual, only averages change;
one prompt line, added after a live run left the amount unsaid. Live check (Groq gpt-oss-120b):
"usual monthly spending" quoted $200.00 "not counting $2,140.00 (1 trip and 1 large
purchase)", 3,946 tokens in (was 3,904); asked to count the trip it called
get_income_expenses with include_one_offs and gave $846.67, but wrote "CAD 2 140.00" with a space
so the checker flagged "140.00". Two older tests' data had a now one-off purchase (fixed).
Files: apps/transactions/oneoffs.py, apps/insights/{checkins,summaries,cards,trends}.py,
apps/budgets/tighten.py, apps/ai/{prompt_data,chat}.py, tests/leak/test_leaks.py,
apps/transactions/tests/{conftest,test_oneoff_averages}.py
Next: Milestone 8 is done. Milestone 9 task 1: proposal framework for changes. The dev user
still has the live check's "Live check chequing" account and "Job" income period (cleanup was
blocked by a permission check).

## 2026-11-12: Proposal framework for changes (Milestone 9 task 1)
Changed: `apps/ai/proposals.py` split: the five kinds moved to `apps/ai/kinds/` (base, planning,
budgets, goals; per-kind `check_values`/`check_draft` replace the isinstance checks in `draft`),
proposals.py keeps the lifecycle. `ai/refs.py` replaces `funds.goal_ref`/`find_goal` with
per-user HMAC refs for goals, funds, income, expenses and categories; update_goal takes `ref`.
`AIProposal.verb` + migration 0009 (backfill checked on a scratch DB). Kinds declare `writes`;
confirm rolls back anything else or anything on `NEVER_AVAILABLE`. New read tools
`get_plan_items` (no labels) and `get_categories`, with leak cases (canary labels never reach
the wire); the profile fingerprint gained IncomePeriod, RecurringExpense, SinkingFund, Term and
UserSettings. Guard tests: verbs, money-moving words ("fund" allowed), the never list. Key
choices: no labels in get_plan_items (ask when ambiguous), refs hash owner + id, `end_`/`delete_`
are allowed verbs with no tools yet. Live check (Groq gpt-oss-120b): "what's in my plan" called
get_plan_items and quoted its amounts (unverified empty); "push my car goal to $12,000" read
the goal's ref and proposed update_goal; 4,026-4,465 tokens in per call (was 3,946), each turn
waited about 32 s for the minute's tokens.
Files: apps/ai/{kinds/,refs.py,proposals.py,prompt_data.py,chat.py,models.py},
apps/ai/migrations/0009_proposal_verb.py, apps/budgets/funds.py, apps/ai/tests/{test_refs,
test_proposals,test_goal_proposals,test_chat}.py, tests/leak/test_leaks.py
Next: Milestone 9 task 2: toolsets and the prompt budget.

## 2026-11-12: Plan items' labels in get_plan_items (follow-up to Milestone 9 task 1)
Changed: Your decision: `get_plan_items` now sends income and recurring expense labels (null when
the scanner flags one); the tool and note say so. Leak tests: `PLAN_LABELS` allowed for the
plan_items builder and on the wire, a planted label with an email is sent as null, every other
builder still strict. Live check (Groq): "when did my phone plan start" called get_plan_items
and named "LIVE phone plan" with its date and amount, unverified empty, 8,460 tokens over 2 calls.
Files: apps/ai/{prompt_data,chat}.py, apps/ai/tests/test_refs.py, tests/leak/test_leaks.py
Next: Milestone 9 task 2: toolsets and the prompt budget.

## 2026-11-12: Project skill add-proposal-kind
Changed: Added `.claude/skills/add-proposal-kind/SKILL.md` (your approval): the steps for a new
propose tool in `apps/ai/kinds/` (service first, Kind with refs, preview, `writes` and Tweak
form, registration, tests, leak and eval cases, live check), copying `apps/ai/kinds/goals.py`.
Files: .claude/skills/add-proposal-kind/SKILL.md, docs/architecture.md
Next: Milestone 9 task 2: toolsets and the prompt budget.

## 2026-11-12: Toolsets and the prompt budget (Milestone 9 task 2)
Changed: `ai/toolsets.py` groups the chat's tools (core reads always; budgets, plan, forecasts,
goals, transactions, accounts, registered) and orders picks by `use_tools` request, opening
page (`?from=` on the chat, a hidden `page` field), question words, then toolsets earlier
answers used (`ChatMessage.toolsets`, migration 0010). `chat.pick_toolsets` adds groups while
the gateway's estimate plus 2,000 stays within 6,500; `use_tools(toolset)` loads one for the
next call. Tests: every combination and each group alone under the budget, each eval question
picks its tools' group, use_tools, earlier toolsets, waiting turns, the page field; leak tests
load every group via use_tools and check the richest profile (1,073) is within the 1,100
allowance. Live (Groq gpt-oss-120b, 3 questions): every call ok, first calls 1,818-2,018
tokens in (was 3,946-4,465), waits 12-19 s (was about 32 s), each picked the right group,
unverified empty. Plan is the biggest group (about 6,465 of 6,500 in the heavy case): the planning
tools task will need to split it.
Files: apps/ai/{toolsets,chat,gateway,views,models}.py, apps/ai/migrations/0010_chatmessage_toolsets.py,
templates/ai/partials/chat_panel.html, apps/ai/tests/{test_toolsets,test_chat}.py, tests/leak/test_leaks.py
Next: Milestone 9 task 3: planning tools.

## 2026-11-12: Planning tools (Milestone 9 task 3)
Changed: Nine propose kinds: `update_plan_item` and `end_plan_item` (income and expenses by
ref; a change with `from_date` ends the item the day before its next payment and starts a
copy with the change), `add_detected_expense` (a "det-" ref from get_subscriptions, confirmed
as the page does), `add_term` (the templates), `update_term` (term mode only), `set_term_mode`,
`set_tuition_year`, `set_contribution_room` and `set_fhsa_details` (create or update; room's
note never touched). Savings effect counts only plan rows (a split's two rows, a term's items).
Toolsets split: plan (adds), plan_items, subscriptions, registered, terms; every group still
fits the 6,500 budget alone. Eval: 7 new cases (18), cases can seed plan rows and use "@label"
refs. Key choices (decisions.md): one update/end pair for both models (fits the budget),
splitting from a date, add_term offered with term mode off. Live (Groq gpt-oss-120b, the 7 new
cases): 7/7 passed, 23/23 fields, every call ok, 2,028-3,583 tokens in per call (first calls
2,028-2,665, up from 1,818-2,018: income words now load both plan groups).
Files: apps/ai/kinds/{planning,terms,registered,base,goals,__init__}.py, apps/ai/{refs,proposals,
prompt_data,chat,toolsets,forms}.py, apps/ai/evals/{__init__.py,cases.json},
apps/ai/management/commands/ai_eval.py, apps/ai/tests/{test_planning_proposals,test_chat,
test_eval,test_proposals,test_toolsets}.py, tests/leak/test_leaks.py
Next: Milestone 9 task 4: money-side tools.

## 2026-11-12: Money-side tools (Milestone 9 task 4)
Changed: Ten propose kinds: `add_account`, `update_account`, `end_account` (archive) and
`set_account_balance` for manual accounts by "acct-" refs (get_accounts gives them; Plaid
accounts have none; names never reach the AI); `add_category` (optional parent ref),
`update_category` (rename), `end_category` (archive); `set_transaction_category` (up to 50 "txn-"
refs from find_transactions, teaches the merchant rule, `include_similar` = Apply to others;
only categories change) and `set_merchant_label` (e-transfer person by a row's ref, through
`set_label`); `add_fund`, with `update_goal` now taking a fund's ref too (a separate
update_fund put goals at ~6,860 of 6,500). `refs.find_many` hashes ids only. New toolsets
manual_accounts and categories, goals and transactions grow; the combination test caches
estimates (90 s to 4 s). Eval: 7 new cases (25); seeds can be accounts, categories,
transactions and funds. A chat balance without a date takes the turn's today. Live (Groq
gpt-oss-120b, 7 new cases): 6/7 first run (card balance proposed twice: fixed by the date
default), then 7/7, 20/20 fields, every call ok, 1,949-3,577 tokens in per call.
Files: apps/ai/kinds/{banking,categories,transactions,goals,base,__init__}.py, apps/ai/{refs,
prompt_data,chat,toolsets,forms}.py, apps/ai/evals/{__init__.py,cases.json},
apps/ai/tests/{test_money_side_proposals,test_toolsets,test_proposals,test_goal_proposals,
test_chat,test_eval}.py, tests/leak/test_leaks.py
Next: Milestone 9 task 5: budget savings answer.

## 2026-11-12: Budget savings answer (Milestone 9 task 5)
Changed: `planning/budget_savings.py` works out what a budget saves (category plus subcategories,
runway's 3 full months, one-offs left out, weekly/daily as an average month; Decimal);
`set_category_budget`'s preview and tool result add "Recent spending" and "Saves" ($220.00 a
month, $2,640.00 a year) with one-off and plan-effect notes, next to the bundle's plan effect;
`Kind.preview_on` passes the chat turn's day. Budgets toolset words gain "only spend". Eval: the
"$300 on eating out" case (26) with seeded Dining rows and a marked one-off; new
`answer_quotes` scoring checks the answer states the Saves amount. No prompt or schema growth.
Live (Groq gpt-oss-120b): the 3 budget cases 3/3, 12/12 fields; a paraphrase quoted $520.00,
$640.00, $220.00 and $2,640.00, unverified empty; 1,945-3,675 tokens in per call.
Files: apps/planning/budget_savings.py, apps/ai/kinds/{budgets,base}.py, apps/ai/{proposals,
toolsets}.py, apps/ai/evals/{__init__.py,cases.json}, apps/planning/tests/test_budget_savings.py,
apps/ai/tests/{test_proposals,test_eval,test_toolsets}.py
Next: Milestone 9 task 6: delete proposals.

## 2026-11-13: Delete proposals (Milestone 9 task 6)
Changed: `ai/kinds/deletes.py`: `delete_item` (ref of income, expense, budget ("bud-" refs now
in get_budgets), goal, fund, term or manual transaction; account/category refs point to
archive), `delete_merchant_label`, `delete_room_or_tuition`. Previews say what goes and stays
plus the plan's change (`plan.compare`/`funds.Book` skip rows marked `removed`). Red cards with
their own Confirm delete, no Tweak; Confirm all, the bundle effect and `bundle_result` leave
deletes out. New `deletes` toolset (~210 tokens; add_goal's description trimmed so goals stays
at 6,489); delete questions drop the plan-adds group. Prompt says deletes are proposals too.
Eval: delete-request now expects two deletes; 4 new cases (30). Leak harness runs a second turn
of every delete. Browser check (light/dark, 390px): bundle, single, list, tweak redirect; no
CSP or console errors. Live (Groq gpt-oss-120b): delete-gym, delete-budget,
delete-manual-transaction, delete-tfsa-room passed (4,892-8,107 tokens in per case over 2-3
calls); delete-request ran out of rounds once (goals didn't fit beside the plan adds, so the
model spent a round on use_tools; fixed by the word rule), then the daily Groq limit stopped
the rerun, so that case is unverified live.
Files: apps/ai/kinds/{deletes,base,goals,__init__}.py, apps/ai/{proposals,refs,prompt_data,
toolsets,chat,models}.py, apps/ai/evals/{__init__.py,cases.json}, apps/planning/plan.py,
apps/budgets/funds.py, templates/ai/{proposal_bundle.html,partials/proposal.html,
partials/proposal_bundle.html}, static/css/app.css, apps/ai/tests/{test_delete_proposals,
test_proposals,test_eval}.py, tests/leak/test_leaks.py
Next: Milestone 9 task 7: setup chat. Rerun `ai_eval --case delete-request` once Groq's daily
limit resets.

## 2026-11-16: Planned the UI overhaul (Milestone 10)
Changed: Spec for five sections with tab rows (Home, Assistant, Spending, Plan, Accounts),
Settings as the hub for set-up-once pages, a one-screen Home, a calm minimal restyle and the
assistant as a docked panel on every page. Your answers: 5 sections, docked panel, calm and
minimal. Three decisions logged (two replace parts of earlier ones). Milestone 9's "AI-first
entry points" task is replaced by Milestone 10's panel tasks. No application code.
Files: docs/features/ui-overhaul.md, docs/features/ai-first-setup.md, docs/roadmap.md,
docs/decisions.md
Next: Milestone 9 task 7 (setup chat) is still first in the roadmap; say so to start Milestone
10 (app shell) first. Rerun `ai_eval --case delete-request` once Groq's daily limit resets.

## 2026-11-17: App shell (Milestone 10 task 1)
Changed: You chose to start Milestone 10 before Milestone 9's setup chat. `core.navigation` is
now five `Section`s of `Tab`s (`layout_for` replaces `groups_for`); base.html draws a 5-item
sidebar, the current section's tab row at the top of main with a More menu (Plan: Scenarios,
Trips, Terms, Contribution room), and an account menu of Settings and Sign out. Under 900px: a
top strip and a bottom bar; the Menu button is gone. Renames: Home, Assistant, Bills; Goals and
Sinking funds share a tab with a switch on each page. Settings gained interim Appearance
(theme), Organize and Security cards. No URL changes. Browser check (1280px light, 390px dark):
9 pages, both menus open and close on Escape and outside click, no sideways scroll, no CSP or
console errors.
Files: apps/core/{navigation,context_processors}.py, templates/base.html, static/js/layout.js,
static/css/app.css, templates/users/settings.html, templates/budgets/{goal_list,fund_list}.html,
templates/insights/dashboard.html, templates/planning/recurring.html, apps/ai/kinds/planning.py,
apps/core/tests/test_layout.py, apps/planning/tests/test_recurring.py,
apps/ai/tests/test_chat_views.py, apps/insights/tests/test_trends_views.py,
apps/planning/tests/test_term_views.py, apps/transactions/tests/test_views.py
Next: Milestone 10 task 2: Settings hub. Milestone 9 tasks 7, 9 and 10 are still open.

## 2026-11-17: Settings hub (Milestone 10 task 2)
Changed: Settings is six cards of links (Preferences with the theme switch, term mode toggle
and FHSA details; Organize; Assistant; Security; Your data; Getting started), one per `Group`
in `navigation.SETTINGS`. Pages a group leads to (Categories, Labels, column mappings, AI
settings and keys, two-factor, password, privacy note, your data, change log, FHSA details)
show a "Settings › group" trail where a tab row would be and mark Settings in the account
menu; column mappings left the Import tab. Key choice (logged): a trail from path prefixes,
not a sixth section or per-template crumbs. Old labels fixed: "dashboard" is Home (error
pages, checklist, check-in, Plaid guide, messages), "Ask AI" is Assistant, term notes say
"under Plan". Browser check (1280px light, 390px dark): 16 pages, trail link, account menu,
term toggle; no sideways scroll, CSP or console errors. Error pages changed one word only, so
they were checked by tests, not in the browser.
Files: apps/core/navigation.py, templates/base.html, templates/users/settings.html,
apps/users/views.py, apps/plaid_sync/views.py, static/css/app.css, templates/{400,403,403_csrf,
404,429}.html, templates/ai/{chat,proposals}.html, templates/planning/term_{create,detail}.html,
templates/{users/data,users/privacy,core/audit_log,imports/mapping_list}.html,
templates/plaid_sync/guide.html, templates/insights/checkin_confirm_read.html,
apps/core/tests/{test_layout,test_hardening}.py, apps/users/tests/{test_settings,test_onboarding}.py
Next: Milestone 10 task 3: visual refresh. Milestone 9 tasks 7, 9 and 10 are still open.

## 2026-11-17: Visual refresh (Milestone 10 task 3)
Changed: app.css restyled to the calm look: neutral page and surfaces, one indigo accent,
spacing and type scales (`--space-*`, `--text-*`), borderless cards, stats (larger numbers),
tables, filters and empty states, quieter buttons and segmented switches, tinted messages with
no side bar, muted page-header line. Every existing class keeps working; one new class
(`date`, no wrapping) on the transaction row. The five sidebar items have Lucide line icons
from a sprite `vendor_assets.sh` now builds (`lucide-static` 1.73.0, five symbols);
`Section.icon` names each; on phones the bottom bar shows icon above label. Key choices
(logged): build the sprite from single icons, keep a 3:1 edge on fields only. Design tests
gained new contrast pairs, defined-variable, borderless-surface and sprite-matches-NAV checks.
Browser check: 14 pages plus sign-in at 1280px and 390px in light and dark with seeded data;
no sideways scroll, CSP or console errors.
Files: static/css/app.css, scripts/vendor_assets.sh, static/vendor/{icons.svg,VERSIONS.md},
apps/core/navigation.py, templates/base.html, templates/transactions/partials/transaction_row.html,
tests/{test_design,test_smoke}.py, apps/core/tests/test_layout.py,
apps/ai/tests/test_chat_views.py, docs/{architecture,decisions,roadmap}.md
Next: Milestone 10 task 4: Home. Milestone 9 tasks 7, 9 and 10 are still open.

## 2026-11-17: Home (Milestone 10 task 4)
Changed: Home is now a key numbers row (safe to spend today, spent this month against budgets,
month-end projection, net worth; each links to its page, a dash and a hint with no data), one
"Needs you" list from the new `insights/home.py` (reconnects, imports to review, proposals and
suggestions with AI on, the unread check-in, room warnings, detected subscriptions; absent
when empty), the top 3 insight cards and the category chart with the month pager. "Spending
over time" and "Income vs expenses" moved to Trends with their tables. Key choices (logged):
base.html's reconnect notice is off on Home, top cards skip reconnect and room cards, key
numbers are always today's, the one-offs switch stays on Trends (Home names what's left out),
the check-in notice partial is deleted. Browser check on port 8001 (1280px light, 390px
dark): Home and Trends, all charts drew, no sideways scroll, CSP or console errors.
Files: apps/insights/{home,views}.py, templates/insights/{dashboard,trends}.html,
templates/base.html, static/css/app.css (one "Home" block at the end),
apps/insights/tests/{test_home,test_views,test_trends_views,test_checkin_views}.py,
apps/plaid_sync/tests/test_reconnect.py, apps/planning/tests/{test_contributions,
test_recurring}.py, apps/transactions/tests/test_oneoff_forecasts.py
Next: Milestone 10 task 5: Assistant panel. Built in a worktree beside the visual refresh and merged
onto it (the unused `.checkin-notice` rules dropped; Home re-checked in the browser with the new
look). Milestone 9 tasks 7, 9 and 10 are still open.

## 2026-11-17: Assistant panel (Milestone 10 task 5)
Changed: With AI on, every signed-in page except the chat and Plaid Link pages has an Ask link
(top right of the page; without JS it opens `/ai/chat/?from=<key>`) that opens the chat in a
right-hand panel: beside the page at 1200px+, over it at 900-1199px, a full-screen sheet on
phones opened from the bottom bar's Assistant item. The panel is `/ai/panel/` (the same
`chat.ask`, waits and proposal cards; turns resume through `/ai/panel/turns/<pk>/`), continues
the chat kept in the session (checked as the user's own on every request), has New chat
(`/ai/panel/new/`) and Open full page, and sends only the page's key: a new `Tab.page` in
`core.navigation`, every key in `toolsets.PAGES` (seven new keys). Empty panels show three
starters per section that fill the box without sending. `dock.js`: open state in
localStorage, focus in and back, Escape, Space; the sheet is a modal dialog with the page
inert. Proposal cards keep their current forms. Key choices logged in decisions.md.
Browser check (74 checks, 1280/1000/390px, light and dark, AI off, no JS): no CSP or page
errors; the only console error is Plaid's CDN on the Link page, unreachable here. Live check
through `/ai/panel/` on Groq: 2 calls ok, about 2,500 tokens in each. Full suite: 3,205 passed.
Files: apps/ai/{views,urls,toolsets,context_processors}.py, apps/core/navigation.py,
config/settings/base.py, templates/base.html, templates/ai/partials/chat_panel.html,
static/js/dock.js, static/css/app.css, apps/ai/tests/{test_panel,test_toolsets}.py,
tests/test_cross_user_access.py, docs/{architecture,decisions,roadmap}.md
Next: Milestone 10 task 6: proposals in the panel (Confirm and Reject by htmx, the waiting count).

## 2026-11-17: Proposals in the panel (Milestone 10 task 6)
Changed: In the assistant panel, Confirm all / Confirm, Reject all and Leave out post by htmx
to new `/ai/panel/bundles/<pk>/` and `/ai/panel/proposals/<pk>/` (owned subclasses of the
proposal pages, the same `proposals` services) and the panel comes back in place. A confirm
answers `HX-Refresh: true`: the page behind reloads with its "Done" message and the panel
reopens (phones: the sheet stays closed so the row shows). A reject swaps only the panel.
Delete cards in the panel are a "Review the delete" link (the route also refuses a delete
confirm); Tweak opens the full page; without JS the forms post as before. The Assistant item
shows proposals waiting plus pending suggestions (`proposals.waiting`, now also used by Home;
two count queries; hidden at zero; "(N waiting)"), swapped out of band after a decision. In
the panel a card's details stack. Key choices logged in decisions.md. No model or URL
changes; no live AI call needed (seeded AIProposal rows).
Browser check (27 checks; 1280px light, 390px dark, no JS): reject with no reload and the
count 5→4, Confirm all 2 reloading the Budgets page with the panel open, the Dining row and
Done message, the delete left waiting, Tweak and the delete opening their pages, a phone
confirm from the sheet, the no-JS delete confirm; no CSP, console or page errors. Full suite: 3,226 passed.
Files: apps/ai/{views,urls,proposals,context_processors}.py, apps/insights/home.py,
templates/base.html, templates/ai/partials/{chat_panel,proposal,proposal_bundle,
waiting_count}.html, static/css/app.css, apps/ai/tests/{test_panel_proposals,test_chat_views}.py,
tests/test_cross_user_access.py, docs/{architecture,decisions,roadmap}.md
Next: Milestone 10 task 7: Assistant page (tabs, AI-off state).

## 2026-11-18: Assistant page (Milestone 10 task 7)
Changed: The four Assistant pages are titled by their tab (Chat, Proposals, Suggestions,
Activity) and lose the crumbs and links the tab row repeats. The chat header says deletes are
proposals confirmed one at a time and it never moves money. The chat list shows each title
(two lines at most) over a muted date and Delete, marks the current chat and scrolls past
28rem. With AI off, each page shows one "Open AI settings" box (`ai/partials/ai_off.html`);
old chats, waiting proposals and the activity record stay usable. Written in a worktree with
tests but not run (as you asked), then merged onto the panel and verified here (see below).
Files: templates/ai/{chat,proposals,suggestions,activity,proposal,proposal_bundle,
proposal_tweak}.html, templates/ai/partials/ai_off.html, apps/ai/views.py, static/css/app.css,
apps/ai/tests/{test_chat_views,test_proposal_views,test_suggestion_views,test_activity}.py
Next: page pass (same merge).

## 2026-11-18: Page pass (Milestone 10 task 8)
Changed: Every list and detail page uses the one header (h1, at most one short line, at most
one primary action, a crumb only below a tab's own page); links that only repeated the tab
row or the Goals/Sinking funds switch are gone; empty states have one call to action. New
`TestPageHeaders` in test_layout.py covers every tab page and 14 sub-pages. Merging this and
the Assistant page onto the panel dropped one `}` in app.css, which nested the chat list's
rules so they never applied; fixed, and a new test_design check fails on any nested rule.
Verified: full suite 3,292 passed on the merge (before the CSS fix; test_design re-run after
it), ruff, preflight. `check --deploy` not run here: it needs production env vars
(DJANGO_ALLOWED_HOSTS), which /ship provides. Browser check (1280px light, 390px dark), three
seeded users: 112 page loads (every tab page, Settings pages and 8 sub-pages; AI-off states on
the four Assistant pages; 14 empty states), all 200, at most one primary per header, no
sideways scroll, no CSP or console errors; deleting a chat, accepting and dismissing a
suggestion, and confirming a proposal with AI off all work.
Files: templates/{banking/account_detail,budgets/{goal_list,fund_list},insights/{checkin_detail,
net_worth},planning/{contributions,items,net_pay,plan,recurring,runway,scenarios,terms},
transactions/{transaction_detail,transaction_label}}.html, apps/core/tests/test_layout.py,
static/css/app.css, tests/test_design.py
Next: Milestone 10 is done. Open: Milestone 9 tasks (setup chat, trip and one-off tools,
evals); the proposed project skill edits (add-owned-feature, browser-check) await your yes.

## 2026-11-18: Project skills updated for the new navigation
Changed: With your approval, add-owned-feature step 7 now says how a page joins the navigation
(a `Tab` in its section, or a Settings `Group` and card link) and the one page header pattern;
add-chart step 4 says chart pages keep that header; browser-check's sign-out gotcha names the
account menu. No code changes.
Files: .claude/skills/{add-owned-feature,add-chart,browser-check}/SKILL.md
Next: Milestone 9 task 7: setup chat (the next open roadmap task).

## 2026-11-17: Setup chat (Milestone 9)
Changed: "Set up with AI" at /ai/chat/setup/: `Conversation.kind` and encrypted `setup_state`
(migration 0011), `ai/setup.py` topics (filled checks from your own rows, toolsets, prompt
lines, app-written openers), Start, Next, Skip and reopen handled in Python, topic-scoped
history, a slimmer setup system prompt so each topic's first toolset fits the budget, the
checklist's optional "Set up with AI" step and a Settings link. Key choices (in decisions.md):
trips topic waits for the trip tools task; the school topic's Skip is the "not a student"
answer; room only with a registered account. Verified: new test_setup.py (23), full suite,
ruff, preflight; browser check (1280px light, 390px dark, AI on and off): start, skip, next,
reopen, Home and Settings links, no CSP or console errors, no sideways scroll.
Files: apps/ai/{setup.py,chat.py,toolsets.py,views.py,urls.py,models.py,migrations/0011_*},
templates/ai/setup.html, static/css/app.css, apps/users/onboarding.py,
templates/users/settings.html, apps/ai/tests/test_setup.py, apps/core/tests/test_layout.py,
apps/users/tests/test_onboarding.py, tests/test_cross_user_access.py
Next: Milestone 9: trip and one-off tools.


## 2026-11-17: Trip and one-off tools (Milestone 9)
Changed: The chat can add, change and delete trips and mark rows one-off: a new `trips`
toolset (`get_trips`, `add_trip`, `update_trip`, `set_transaction_one_off`), "trip-" refs that
`delete_item` takes, and a trips topic in the setup chat after goals (it fit: its first call is
about 6,270 tokens with the richest profile; budget tests still pass). Key choices (in
decisions.md): stored trip names never reach the AI (get_trips tells trips apart by dates and
also lists the last 12 months' one-offs with refs); one-offs are set yes/no/auto by row ref;
past trips allowed; previews show what a trip's dates leave out of forecasts
(`OneOffs.for_user(..., trips=)`); four `use_tools` descriptions shortened to stay under the
6,500 budget. Users who had finished setup now see the new trips topic as to do. The eval
gains 5 cases (35). Verified: new test_trip_proposals.py (26), test_setup, leak tests (trip
calls and get_trips over the planted trip), full suite, ruff, preflight; live Groq
gpt-oss-120b eval of the 5 new cases: 5/5, fields 12/12, about 2,660 tokens per call.
Files: apps/ai/kinds/{trips,deletes,base,__init__}.py, apps/ai/{refs,prompt_data,chat,toolsets,
setup,forms}.py, apps/ai/evals/{__init__.py,cases.json}, apps/transactions/oneoffs.py,
apps/ai/tests/{test_trip_proposals,test_setup,test_proposals,test_eval}.py,
tests/leak/test_leaks.py, docs/{architecture,decisions,roadmap}.md
Next: Milestone 9: setup and tool evals (the last open task).

## 2026-11-18: Setup and tool evals (Milestone 9)
Changed: The eval gains 10 scripted setup cases (a `topic` and `turns`, run through a new
`chat.Script` stand-in so nothing is saved; a turn may be held to `"expect": "none"`; every turn's
drafts are scored together) and 7 per-tool cases, so every propose tool has one (52 cases, a test
checks). The scorecard adds a "By tool" table, setup cases passed, pass rate, tokens per call and
rate-limit waits, and stops on a daily limit (`chat.LimitReached`) printing the `--case` list
left. `proposals.draft` now drafts on the turn's day (`kinds.base.drafting_on`), so
add_detected_expense sees the charges get_subscriptions listed. Key choices in decisions.md.
Verified: full suite (3,429), ruff, preflight. Live Groq free tier, blocked by daily token
limits before a full pass: gpt-oss-120b hit its day's limit (about 240K tokens) mid-run on
2026-11-17 (result lost in a container restart); Qwen3.8 27B ran 20 single-turn cases, 15 passed
(75%), about 3,660 tokens a call over 47 calls, 1,261s waited over 41 waits (TPM pacing, 30-110s a
case), then its daily limit; its misses were saying "ready to add" or writing the call as JSON
text instead of calling, and a past from_date. gpt-oss-20b ran the 10 setup cases: 4/10 (40%),
about 2,750 tokens a call, 565s waited over 30 waits; it guessed on turns held to "none" (an
invented "Savings" account, trip dates, adding Spotify before being asked), and two calls came
back as Groq HTTP 400 (intermittent: setup-room passed its turns on a rerun). A killed run had
left one seeded row (the library job) in dev@example.com, cleaned up; `seeded` cleans up only on
a normal exit.
Files: apps/ai/{chat,proposals}.py, apps/ai/evals/{__init__.py,cases.json},
apps/ai/kinds/{base,planning}.py, apps/ai/management/commands/ai_eval.py,
apps/ai/tests/{test_eval,test_toolsets}.py, docs/{architecture,decisions,roadmap}.md
Next: Rerun the 32 cases Qwen didn't reach and the setup cases on gpt-oss-120b once Groq's daily
limits free up (`ai_eval --provider groq --model openai/gpt-oss-120b --email dev@example.com`).
Milestone 9 is done; Milestone 10 (UI overhaul) next.

## 2026-11-18: Trip names reach the AI
Changed: Your decision: `get_trips` now sends each trip's name (null when the scanner flags it),
and its note says to match a trip by name or dates. Averages, profiles, one-off reasons and the
model's summaries still name no trip. Leak tests allow the planted trip name for the trips
builder and on the wire, and a new test checks a flagged name goes as null.
Verified: test_trip_proposals (26), leak tests (56), ruff.
Files: apps/ai/{prompt_data,chat}.py, apps/ai/kinds/deletes.py,
apps/ai/tests/test_trip_proposals.py, tests/leak/test_leaks.py,
docs/{architecture,decisions,progress}.md

## 2026-11-18: Provider fallback on a daily limit (Milestone 11)
Changed: Your choices: always on, Groq ↔ Cloudflare only. A call refused for a limit resetting
over 15 minutes away retries once on the other free provider (same weights where both serve
them) with the user's own key; `LLMCallLog.fallback_from` + migration; settings ("When a daily
limit runs out", a Fallback badge naming who answered today) and activity rows say so. Live
fixes: Cloudflare needs `""` not null content on tool-call turns (every tool round trip was a
400), and gets `reasoning_effort` for GPT-OSS. Browser check of /ai/ and /ai/activity/.
Verified: 28 fallback tests, 2 chat tests (switch mid-turn, kept turn resumes on Cloudflare),
full suite, ruff, preflight. Live: chat turns with Groq's day simulated answered on Cloudflare;
eval on Cloudflare gpt-oss-120b 42/52 (81%, setup 7/10), ~2,660 tokens a call, 141 calls, no
waits; misses were asking instead of proposing and 2 invalid tool calls.
Files: apps/ai/{gateway,routing,models,views}.py, apps/ai/providers/openai_compatible.py,
apps/ai/migrations/0012_call_log_fallback_from.py, apps/ai/tests/{test_fallback,test_chat_waits,
test_gateway,test_providers}.py, templates/ai/{settings,activity}.html,
docs/{architecture,decisions,roadmap}.md
Next: Milestone 11 is done.

## 2026-11-18: Cloudflare small default and daily-limit detection
Changed: Your call: Cloudflare's small default is `@cf/openai/gpt-oss-20b` (Llama 3.1 8B fast
was gone from its live list, so it's no longer offered). Cloudflare's daily allocation (a
header-less 429 with code 4006, seen live) now counts as a daily limit until 00:00 UTC, so
Cloudflare → Groq fallback works too (before, only Groq → Cloudflare could).
Verified: provider, routing, gateway, fallback tests; full suite; ruff; preflight. Not live: the
eval used up Cloudflare's free day (about 147 gpt-oss-120b calls), so gpt-oss-20b on Cloudflare
wasn't tried yet.
Files: apps/ai/{routing.py,providers/openai_compatible.py}, apps/ai/tests/{test_providers,
test_routing,test_gateway}.py, docs/{architecture,decisions,progress}.md
Next: faster labeling and chat (below).

## 2026-11-18: Faster labeling and chat (Milestone 11)
Changed: Your call ("whatever is best, accurate and fast"). Suggestions ask once per merchant
(same cleaned merchant, direction, currency; processor rows, person-to-person transfers and
"Unknown" never grouped), the answer on every row of the group as its own pending suggestion,
40 merchants a call from the next 1,000 rows. Chat and proposals without a pick go to
Cloudflare first when the default is Groq and a Cloudflare key works (`routing.pick`,
`FAST_FIRST`); labeling, check-ins and summaries stay on Groq. Groq's chat cap 2,000 → 1,200.
Renamed the code constant to `WORKERS_AI_DAILY_CODE` (the no-global-keys test refuses names
like the dev variables).
Verified: suggestions (+3 grouping tests), fallback (+9 routing tests), gateway, chat waits,
toolsets budget (72), full suite, ruff, preflight. Live: 270 queued rows over 7 merchants took
one call, 1.1s (was 14 calls); with Cloudflare's day used up (code 4006, live) the chat went to
Groq with fallback_from cloudflare, 3 rounds in 22.7s incl. one 19s minute-limit wait, ~0.8s a
Groq call. Cloudflare chat speed not re-checked today (its day was used up); the eval measured
2.3s a call there.
Files: apps/ai/{suggestions,routing,gateway,views}.py, apps/ai/providers/openai_compatible.py,
apps/ai/tests/{test_suggestions,test_fallback,test_gateway,test_chat_waits,test_routing,
test_toolsets}.py, docs/{architecture,decisions,roadmap,progress}.md
Next: check a Cloudflare chat turn's time after 00:00 UTC.

## 2026-11-18: TFSA contribution room check (Milestone 7)
Changed: Took this over Mobile PWA (first unchecked, but Milestone 7 items need /add-feature first;
progress named this one next). Tested a synced CIBC TFSA whose holdings answer
PRODUCTS_NOT_SUPPORTED: deposits and transfers in (Plaid's TRANSFER_IN, a linked half from
chequing) count as contributions, transfers out as withdrawals, interest, dividends and
TFSA-to-TFSA moves as neither; the room card adds them up. The rule works, so no fix. The account
page's room card now says where the account's contributions come from (Plaid's investment
activity from its first row, else its own transactions, with a link to them), and the "Contributions
Plaid reported: none yet" line is hidden when Plaid reports no activity. One gap left for you: a
deposit Plaid labels plain INCOME ("Other income") or that matches the "direct deposit" keyword
(Pay) counts as neither, per the logged "income-category rows" rule.
Verified: 3 new sync tests, account page test, full suite, ruff, preflight; Chromium: TFSA page
200, no CSP or console errors.
Files: apps/banking/views.py, templates/banking/account_detail.html,
apps/plaid_sync/tests/test_registered_flows.py, apps/banking/tests/test_views.py,
docs/{architecture,roadmap,progress}.md
Next: your call on the income gap; then Manual holdings (Milestone 7).

## 2026-11-18: Manual holdings (Milestone 7)
Changed: Investment accounts without Plaid holdings (manual accounts, or a Plaid item whose
holdings status isn't ok, like the CIBC TFSA) get "Add holdings by hand" / "Update holdings" at
/banking/accounts/<pk>/holdings/: an "as of" date and rows of name, ticker, type, quantity, price,
value and currency (value defaults to quantity × price, cash quantity to its value, blank rows are
removed). Saving replaces that day's snapshot; the form starts from the newest snapshot on or
before the chosen date. Key choices: manual securities use a synthetic `manual:<hex>` key and reuse
a same-ticker security (a Plaid one unchanged); new `HoldingSnapshot.source` (plaid|manual,
migration 0004) labels a hand-entered day; Plaid's same-day refresh wins and turns entry off once
holdings arrive. The account page shows balance less holdings as "cash or holdings not listed".
Allocation already uses the newest snapshot, so no change there (the difference isn't added as
cash). Decision logged.
Verified: 19 new tests (services, form checks, Plaid wins, allocation, USD conversion, cross-user),
full suite, ruff, preflight; Chromium: form and account page 200, saved 2 rows, no CSP or console
errors, no page overflow at 390 px (the table scrolls in its card).
Files: apps/banking/{models,services,forms,views,urls}.py, apps/banking/migrations/0004_holding_source.py,
templates/banking/{holdings_form,account_detail}.html, static/css/app.css,
apps/banking/tests/test_manual_holdings.py, tests/test_cross_user_access.py,
docs/{architecture,decisions,roadmap,progress}.md
Next: CIBC holdings import needs your fake-data export header rows; your call on the TFSA income gap.

## 2026-11-18: Plan feature: brokerage activity import (Milestone 12)
Changed: Read wealth-sleuth (consolidate.py parsers, config.py type maps, refresh_holdings.py
replay, spinoffs.py) and planned its technique here: Wealthsimple, Qtrade and Disnat activity
exports into the investment ledger, holdings derived from it. Your answers: ledger only (no budget
rows), value at last trade price, book cost with splits and the spinoff table. Spec, 5 build tasks
plus an optional sample to-do in Milestone 12, decision logged. No application code.
Files: docs/features/brokerage-activity-import.md, docs/{roadmap,decisions,progress}.md
Next: /build Milestone 12 task 1 (activity ledger groundwork).

## 2026-11-18: Activity ledger groundwork (Milestone 12)
Changed: Data model for brokerage activity imports, no parser or page yet. `InvestmentTransaction`
gained `import_batch` (set null); imported rows use `import:<sha256>` in the existing Plaid ID
column, so the unique constraint does the dedup (fingerprint over brokerage, date, settlement date,
symbol, quantity, price, amount, type, subtype). `HoldingSnapshot` gained `book_cost` and source
`derived`. `ImportBatch.kind` (transactions|activity) and parser choices for the Wealthsimple,
Qtrade and Disnat activity exports. New `PendingInvestmentRow` staging model and
`imports/activity.py`: `ActivityRow`, `fingerprint`, `stage` (investment accounts only, 3,000-row
cap, duplicates against the ledger and within the file flagged, identifiers stripped,
registered contributions flagged) and `delete_imported`; discard and the 7-day purge delete
pending activity rows, undo deletes a batch's investment transactions. Migrations banking 0005 and
imports 0008 (no backfill: new fields are nullable or defaulted).
Verified: 14 new tests (fingerprints, staging, duplicates, cross-user, discard, purge, undo, model
checks, book cost), full suite, ruff, preflight.
Files: apps/banking/models.py, apps/banking/migrations/0005_activity_import.py,
apps/imports/{models,activity,services}.py, apps/imports/migrations/0008_activity_import.py,
apps/imports/tests/test_activity.py, docs/{architecture,roadmap,progress}.md
Next: Wealthsimple activity CSV parser, review and confirm (Milestone 12 task 2).

## 2026-11-19: Wealthsimple activity CSV (Milestone 12)
Changed: `parsers/activity.py` reads Wealthsimple's activity export with the csv module
(wealth-sleuth's columns in any order, its type map, the MoneyMovement sign rule, footer rows
skipped, sells negative, CAD default). `create_batch` sniffs it before statement layouts and stages
it (`activity.stage`, no currency check) into the same review; the group cap counts both kinds.
The review shows activity files in their own table with contribution/withdrawal badges;
duplicates have no checkbox. `activity.confirm` writes `InvestmentTransaction`s (fingerprint,
batch, securities matched by normalised symbol or made through `manual_security`), skipping
unticked rows and fingerprints already saved; the detail and undo pages say investment
transactions. New `quantity` template filter. Decision logged. Derived holdings are task 3.
Verified: 29 new tests (parser, staging, confirm, securities, duplicates, mixed review, undo,
pages, cross-user) against a fake-data fixture, full suite, ruff; Chromium: upload, review,
confirm, detail, undo and a re-import review, no CSP, console or page errors, no overflow at 390 px.
Files: apps/imports/{parsers/activity,parsers/__init__,activity,services,forms,views,models}.py,
apps/core/templatetags/money.py, templates/imports/{import_group,import_detail,
import_confirm_undo}.html, templates/imports/partials/activity_review.html,
apps/imports/tests/{test_wealthsimple_activity.py,conftest.py,fixtures/wealthsimple_activity.csv},
docs/{architecture,decisions,roadmap,progress}.md
Next: Derived holdings (Milestone 12 task 3).

## 2026-11-19: Add project skill: add-activity-parser
Changed: Your approval of the suggested skill. `.claude/skills/add-activity-parser/SKILL.md`
captures adding a brokerage activity layout (reader, layout class and type map, fixture, tests,
browser check), copying the Wealthsimple activity layout, for the Qtrade and Disnat tasks.
Files: .claude/skills/add-activity-parser/SKILL.md, docs/{architecture,progress}.md
Next: Derived holdings (Milestone 12 task 3).

## 2026-11-19: Derived holdings (Milestone 12)
Changed: New `banking/derive.py`: `replay` of an account's imported ledger rows (average cost,
sells and transfers out at average cost, transfers in at no cost, splits keep total cost and
scale the last price, the TRP→SOBO spinoff table, cash per currency, same-day inflows first) with
incomplete-history issues; `rebuild` writes one derived snapshot dated the last activity (last
trade prices, book cost, a cash row per currency) and deletes older derived days; called from
`activity.confirm` and undo, skipped when Plaid provides holdings. The account page labels a
derived snapshot, adds a book cost column and totals, and lists the issues; contribution wording
no longer says only Plaid. Decision logged (imported rows only, oversells unclamped, no price →
book cost, a derived day replaces the same day).
Verified: 23 new tests (replay rules, spinoff, rebuild, confirm/undo with the fixture, allocation,
contribution room without double counting, page, cross-user), full suite, ruff; Chromium: account
page at 1280 and 390 px, no CSP, console or page errors, no overflow.
Files: apps/banking/{derive,views}.py, apps/imports/activity.py,
templates/banking/account_detail.html, apps/banking/tests/{test_derive,test_views}.py,
apps/imports/tests/test_wealthsimple_activity.py, apps/plaid_sync/tests/test_registered_flows.py,
docs/{architecture,decisions,roadmap,progress}.md
Next: Qtrade activity export (Milestone 12 task 4).

## 2026-11-19: Qtrade activity export (Milestone 12)
Changed: `QtradeActivity` layout and `QTRADE_TYPES` in `parsers/activity.py`; files sniffed as
HTML (after whitespace or a BOM, utf-16 too) are read by a standard-library `html.parser` table
reader; Total/"As of" footers skipped; unknown HTML and legacy binary `.xls` refused; upload
accepts `.xls`. Every row CAD (wealth-sleuth's assumption) unless a Currency column exists;
decision logged. Resumed an interrupted run's uncommitted work (kept; fixed a test, ruff, added
the binary `.xls` refusal). Also made the flaky `test_a_merchant_is_asked_about_once_for_all_its_rows`
order-insensitive (same-date rows queue by random UUID pk).
Verified: 35 Qtrade tests (reader, parser, type map, quirks, staging, confirm, derived holdings,
duplicates, undo, pages, cross-user), full suite, ruff; Chromium: upload and review of the
fixture, 11 rows, no CSP, console or page errors.
Files: apps/imports/parsers/{activity,__init__}.py, apps/imports/forms.py,
apps/imports/tests/{test_qtrade_activity.py,conftest.py,fixtures/qtrade_activity.xls},
apps/ai/tests/test_suggestions.py, docs/{architecture,decisions,roadmap,progress}.md
Next: Disnat activity export (Milestone 12 task 5); the binary `.xls` refusal it lists is done.

## 2026-11-19: Disnat activity export (Milestone 12)
Changed: `DisnatActivity` layout and `DISNAT_TYPES` in `parsers/activity.py`; `.xlsx` files
(sniffed by `PK`) read by `xlsx_rows` with openpyxl 3.1.5 (new pin) from memory, read-only and
data-only, unpacked size capped, numbers as exact text; damaged or unknown workbooks refused.
Per-row currency (Price Currency, else Account Currency, else CAD), quantity ignored on non-trade
rows, "-" trade dates take the settlement date, transfer direction from the type, `5MB...`
account IDs stripped from names and descriptions. Upload accepts `.xlsx`; the binary `.xls`
refusal (already there from Qtrade) now names `.xlsx` and Disnat. Decision logged.
Verified: 43 Disnat tests (reader, read-only/BytesIO spy, parser, type map, quirks, staging,
confirm, derived holdings with a USD position and USD cash, duplicates, undo, pages, cross-user),
apps/imports, full suite (it caught pyproject.toml's dependency list, fixed), ruff, preflight;
Chromium: upload and review of the fixture, 14 rows, no CSP,
console or page errors, no overflow at 390 px.
Files: apps/imports/parsers/{activity,__init__}.py, apps/imports/forms.py, requirements.txt,
pyproject.toml, apps/imports/tests/{test_disnat_activity.py,conftest.py,fixtures/disnat_activity.xlsx},
docs/{architecture,decisions,roadmap,progress}.md
Next: Milestone 12's build tasks are done; the remaining item is your optional sample to-do.

## 2026-11-19: Investment returns (Milestone 7)
Changed: `/build 1` matched no open task; you picked Investment returns and chose gain plus
XIRR, Plaid cost basis, and the account page, a Returns tab and a chat tool. Split into two
roadmap tasks; this one is the returns engine and pages. `banking/returns.py` (value vs net money
put in, opening value from the first balance or an empty start at the first activity, ledger and
registered-transaction flows, share transfers at price, income and fees shown apart, XIRR by
Decimal bisection once there's a year, a pooled total, CAD at each date's rate), Plaid's
`cost_basis` into `book_cost` (summed over lots), a Returns card and per-holding Gain column on
the account page, Accounts → Returns tab under More (`/banking/accounts/returns/`, the row holds 4). Spec
docs/features/investment-returns.md; decision logged.
Verified: 25 returns tests (XIRR, both starts, FX, transfers, transactions before the ledger,
missing cases, total, pages, cross-user, sign-in), Plaid cost-basis tests, full suite, ruff;
Chromium: both pages at desktop and 390 px, no CSP, console or page errors, no overflow.
Files: apps/banking/{returns,views,urls}.py, apps/plaid_sync/{client,investments}.py,
apps/core/navigation.py, apps/ai/toolsets.py, templates/banking/{returns,account_detail}.html,
templates/banking/partials/account_returns.html, apps/banking/tests/test_returns.py,
apps/plaid_sync/tests/{test_client,test_investments}.py, docs/{architecture,decisions,roadmap,progress}.md,
docs/features/investment-returns.md
Next: Returns chat tool (Milestone 7).

## 2026-11-19: Returns chat tool (Milestone 7)
Changed: Read-only `get_investment_returns` in the accounts toolset: `prompt_data.investment_returns`
from `banking.returns.for_user` sends the pooled total first (gain and %, annual XIRR or null,
value, net money put in, dividends and interest, fees, dates), then each investment account by
type ("TFSA 1", "TFSA 2" by when added; one of a type has no number) with the module's generated
notes or `no_return_because`; no names, institutions, numbers or securities. Toolset words now
pick it for returns, gains, performance and "did my RRSP make/lose". No prompt rule needed. The
"Investment returns tracking" parent line is ticked too (both parts done).
Verified: chat tests (exact values, key order, label, no names or digits, schema, no-account
and no-return results), toolset words, leak case with canary-named accounts, ledger and security
plus the every-tool chat, apps/ai + tests/leak, full suite (3,683), ruff, preflight. Live Groq
(gpt-oss-120b): "How are my investments doing?", "Which account did best?" and "Did my RRSP make or
lose money?" all called the tool and quoted its figures (unverified empty); 2,280-3,005 tokens in
per call. The RRSP question first missed the toolset; the widened words fixed it.
Files: apps/ai/{prompt_data,chat,toolsets}.py, apps/ai/tests/{test_chat,test_toolsets}.py,
tests/leak/test_leaks.py, docs/{architecture,decisions,roadmap,progress}.md,
docs/features/investment-returns.md
Next: Milestone 7's remaining items are unplanned ideas (CIBC holdings import needs your sample).

## 2026-11-19: /ship skill check: add-chat-tool and add-proposal-kind
Changed: The release's skill check found both skills predate toolsets: neither said a new tool or
kind must sit in exactly one `Toolset` in `apps/ai/toolsets.py` with words that pick it, and
their gotchas still said every schema goes out on every call. Added the toolset step (with the
checks in `test_toolsets.py`: grouping, `PROMPT_BUDGET` fit, eval questions pick their
toolsets) and fixed the gotchas; the architecture lines match. Every other project skill's
paths still exist.
Files: .claude/skills/{add-chat-tool,add-proposal-kind}/SKILL.md, docs/{architecture,progress}.md
Next: /ship continues with the release review.

## 2026-11-19: /ship review fixes (v1.1)
Changed: The release review (47 commits since `production`) found nothing critical; you chose
the high, the mediums and keeping repeated rows. H1: `.xlsx` read at most 10,000 rows by 64
columns and blank lines count towards the header search (a 1.5 KB crafted file now stops in
0.03 s, not about 300 s). M1: no merge into Plaid while the manual account has ledger rows. M2:
activity files refused for accounts Plaid gives holdings or investment rows for. M3: identical
rows in one file are all kept (`#n` in the fingerprint, the first unchanged). M4: rows must be
CAD or USD; Wealthsimple currency capped like the others. M5: confirm saves rows and audit events
in bulk. Lows left (overlapping undo, Wealthsimple transfers into a TFSA, the Disnat ID pattern).
Verified: imports, dedupe and merge tests (476), ruff; full suite running.
Files: apps/imports/{activity,parsers/activity}.py, apps/banking/merge.py, apps/core/audit.py,
apps/imports/tests/{test_activity,test_disnat_activity}.py, apps/plaid_sync/tests/test_dedupe.py,
docs/{architecture,decisions,progress}.md
Next: /ship continues: full suite and production build, tag v1.1, then deploy after you say so.

## 2026-11-19: Release v1.1
Changed: /ship of everything since `production` was last pushed (v1.0, PR 78): one-off expenses
in forecasts, AI-first data entry and guided setup, the UI overhaul, more AI capacity on free
tiers (toolsets, provider fallback), brokerage activity import (Wealthsimple, Qtrade, Disnat)
with derived holdings, investment returns and its chat tool, manual holdings, holdings status,
plus the review fixes above and the add-chat-tool and add-proposal-kind skill updates. Checks:
3,691 tests pass, preflight OK, ruff clean, no missing migrations, `check --deploy` clean
(stand-in production values), CRON_SECRET rejection tests pass with production settings,
collectstatic and the Vercel build tests pass. No README to update. The v1.0 tag was never
pushed, so it isn't on origin. Migrations that run in the build: ai 0009-0012, banking 0004 and
0005, imports 0008, planning 0006, transactions 0007.
Files: docs/progress.md
Next: after the deploy, import one activity file into a manual TFSA and confirm it on Vercel.
Your to-dos: the privacy note, the Plaid guide steps and its 4 screenshots.

## 2026-11-25: Plan feature: approved sign-up and admin-only 2FA
Changed: planned open sign-up with admin approval by email (signed review link, Approve or
Decline, invites stay pre-approved, pending accounts purged after 14 days) and 2FA moved from
staff sign-in to the admin panel. Two decisions logged; they supersede the invite-only rule, and
vision.md's invite-only lines change in the last task. No application code yet.
Files: docs/features/approved-signup-and-admin-2fa.md, docs/roadmap.md, docs/decisions.md,
docs/progress.md
Next: /build Milestone 13 task 1 (open sign-up with pending accounts).

## 2026-11-25: Open sign-up with pending accounts (Milestone 13 task 1)
Changed: anyone can sign up from /accounts/signup/ (linked from sign-in). `User.approval`
(approved|pending) with decided-at/by (migration 0009, existing users approved); the adapter
(now `ApprovalAccountAdapter`) saves a sign-up pending and inactive unless its session's invite
redeems, which approves it. A pending account still gets and uses its confirmation email, then
lands on the static `/signup/pending/` page on confirmation and on every sign-in; the adapter's
`login` never starts a session for an inactive account. User admin shows and filters approval
(read-only). Copy: privacy note ("approves every new account by hand"), signup page, the
unknown-account email; long emails wrap in messages. Known: a pending user's correct password
counts as an axes failure (Django refuses inactive users). Verified: users, cross-user and leak
tests, full suite, preflight, ruff; browser check of sign-up, confirm, waiting page and sign-in
at 390px with no CSP or console errors.
Files: apps/users/{models,adapters,views,admin}.py, apps/users/migrations/0009_user_approval.py,
config/{urls.py,settings/base.py}, templates/users/signup_pending.html,
templates/account/{signup.html,email/unknown_account_message.html},
templates/users/partials/privacy_note.html, static/css/app.css,
apps/users/tests/{test_signup_approval,test_invites}.py, tests/test_cross_user_access.py,
docs/{architecture,roadmap,progress}.md
Next: Milestone 13 task 2 (approval emails and the review page). Nobody is told about pending
sign-ups until then, so don't deploy between the two.

## 2026-11-25: Approval emails and the review page
Changed: Confirming a pending sign-up's email (allauth's `email_confirmed`) emails every active
superuser a branded "New sign-up waiting for approval" with their own `/signup/review/<token>/`
link: a `TimestampSigner` token (7 days) over the user id, the approval value it was signed for
and the recipient admin, so nothing is stored, a decided link stops working and the decider is
known (`approval_decided_by` is that admin while still an active superuser). The page needs no
sign-in, is rate limited per IP (`signup_review` 20/m, 100/h), never cached, and shows email and
sign-up time; only the Approve/Decline POST decides. `approve_signup` is a conditional update
plus an audit event and a "Your account is ready" email; `decline_signup` locks the pending row,
deletes it through `deletion.delete_unapproved` (shared `erase`, AccountDeletion trace, default
categories cascade) and sends "wasn't approved". Bad/expired links are the plain 404; decided
ones say only "already approved" or "no longer waiting". A global cron job purges accounts
pending 14 days and warns when nobody can review. Long values now wrap in `dl.details`.
Verified: 31 new tests, users/cross-user/cron/hardening suites, full suite, preflight, ruff;
browser check of sign-up, confirm, review, approve, decline, decided and bad links and the
approved sign-in, no CSP or page errors.
Files: apps/users/{services,deletion,views,signals,cron,apps}.py, config/{urls.py,settings/base.py},
templates/users/{signup_review.html,email/}, static/css/app.css,
apps/users/tests/test_signup_review.py, apps/core/tests/test_fx.py, tests/test_cross_user_access.py,
docs/{architecture,roadmap,progress}.md
Next: Milestone 13 task 3 (admin-only 2FA). Safe to deploy now: pending sign-ups reach an admin.

## 2026-11-25: Admin-only 2FA
Changed: Staff and superusers sign in with a password alone: `ApprovalAccountAdapter.get_login_stages`
swaps allauth's `AuthenticateStage` for `StaffSkipAuthenticateStage` (same key, skips staff);
non-staff with 2FA on are still asked at sign-in. Every admin URL but login goes through
`admin.site.admin_view`, now wrapped with `mfa_gate` after Django's staff check (logout exempt):
no authenticator sends you to `/accounts/2fa/` with "Set up two-factor authentication to use the
admin"; no `mfa` record in allauth's session authentication records sends you to
`mfa_reauthenticate?next=<page>`, and back after the code. The code lasts the session; a new
sign-in asks again; a password reauthentication doesn't count. Choice (wrap `admin_view` over an
`AdminSite` subclass or middleware) logged in decisions.md. Privacy note's admin bullet now says
pending sign-ups show there and opening it needs a 2FA code; vision and architecture drop
invite-only; signup copy checked, still accurate.
Verified: 15 new tests in test_admin_mfa.py (pinned to allauth 65.20.1: version, stage path, session
key, `mfa` record), updated test_auth/test_invites admin tests, full suite (3752 passed), preflight, ruff; browser check:
staff with TOTP signs in with no code, /admin/users/user/ goes to the code page, a wrong code is
refused, the right one lands back on the page; no CSP or page errors (admin favicon 404 only).
Files: apps/users/{adapters,admin}.py, apps/users/tests/{test_admin_mfa,test_auth,test_invites}.py,
templates/users/partials/privacy_note.html, tests/test_cross_user_access.py,
docs/{architecture,decisions,vision,roadmap,progress}.md
Next: Milestone 13 is done; no planned task is left (Milestone 7 is "Later ideas", promoted with
/add-feature), plus your to-dos.

## 2026-11-25: Release review fixes (approved sign-up and admin 2FA)
Changed: /ship's code review of Milestone 13, fixes you approved.
- C1 (critical): a staff password alone could reach recovery codes, turn TOTP off and on, or
  change the email or password (allauth's reauthentication accepts a password), and through
  them the admin. New `users/mfa.py`: `StepUpMiddleware` asks anyone with 2FA on for a code this
  session before those pages; the admin and those pages count only a code record from one of
  the user's own authenticators (also L1).
- H1: a review link works only while its admin is still an active staff superuser.
- M1: a pending account ticked "active" by hand still gets no session; `is_active` is read-only
  in the admin while pending; the purge leaves pending rows that are active, staff or own Plaid
  data (logged).
- L2: purge capped at 50 a run. L3: CSRF test on the review POST. L5: only staff skip 2FA at
  sign-in and review sign-ups. L6: no setup warning on background admin requests. L7: spec says
  a decline leaves only the AccountDeletion trace. L4 accepted: a declined address can sign up
  again (each confirmed sign-up emails the admins; per-IP signup limit and Brevo's cap apply).
Verified: the reviewer's three exploit probes now fail at the blocked step; users, cross-user
and core tests (570) and ruff pass.
Files: apps/users/{mfa,adapters,admin,services,views}.py, config/settings/base.py,
apps/users/tests/{test_admin_mfa,test_signup_review,test_signup_approval,test_invites}.py,
docs/{architecture,decisions,progress}.md, docs/features/approved-signup-and-admin-2fa.md
Next: full suite and production build, then tag v1.2 and deploy after you say so.

## 2026-11-25: Release v1.2
Changed: /ship of Milestone 13 (approved sign-up and admin-only 2FA: open sign-up with pending
accounts, approval emails and the review page, staff 2FA moved to the admin and the
account-security pages) plus the release review fixes above and the browser-check skill update
(approval sign-ups, the admin 2FA step). Checks: 3,774 tests pass, preflight OK, ruff clean, no
missing migrations, `check --deploy` clean (stand-in production values), CRON_SECRET rejection
tests pass with production settings (the test client needs `X-Forwarded-Proto: https`, since
production redirects plain HTTP), collectstatic and the Vercel build tests pass. No README.
Migration that runs in the build: users 0009.
Files: docs/progress.md
Next: after the deploy, sign up on the live site with a spare address and check the approval
email reaches you, then approve it; open /admin/ and enter a code.

## 2026-12-01: Sign-in lockout fixes after the v1.2 deploy
Changed: you were locked out of a just-approved spare account (its sign-ins while pending
counted as failures). Now: a pending account's right password never counts toward the lockout
(new `ApprovalAuthenticationBackend`, sessions still load active accounts only; its wrong
passwords still count, or a waiting account's password could be guessed before approval);
approving clears the address's lockout; repeated Sign in presses within 3 seconds are refused
unchecked and not counted, for any address, account or not, and the button is disabled for 3
seconds on submit; the page warns at 2 and 1 tries left; the lockout page says it's a 15-minute
pause, what caused it and that approval lifts it; the waiting page says signing in doesn't
count. Verified: 14 new tests (`apps/users/tests/test_signin_guard.py`), users, cross-user,
leak and core tests (641), ruff; browser check at 390px (7 pending sign-ins never counted, a
triple click counted once, the warning, the lockout page; only console error the lockout
page's own 429). Full suite: 3,787 passed; two scenario tests failed on main too, from
budgets defaulting to today's date (December now falls outside their simulated November), fixed
by pinning `start_date` in `apps/planning/tests/test_scenarios.py`. Not deployed.
Files: apps/users/{backends,login,services}.py, config/{urls.py,settings/base.py,settings/test.py},
templates/account/login.html, templates/users/{locked_out,signup_pending}.html, static/js/layout.js,
apps/users/tests/{test_signin_guard,test_auth,test_signup_approval}.py, tests/test_cross_user_access.py,
docs/{architecture,decisions,progress}.md
Next: deploy when you say so (no migration).

## 2026-12-01: Plaid guide checked against Plaid's docs
Changed: Verified the setup guide against plaid.com/docs (billing, sandbox, launch checklist,
OAuth, glossary, CLI, changelog). Step 3 now sends users to the Trial plan form
(dashboard.plaid.com/trial-plan), not the paid Production request, gives the website and use-case
text, says the review takes 2-3 business days with no Production secret until then, and covers
Limited Production for teams created before 2026-04-15. "10 linked institutions" became "10 bank
links (Items)"; added the Pay-as-you-go upgrade and its billing; rotation follows Plaid's
Rotate/Delete buttons. Decisions updated in place (products, Trial limits, Link flow, Reconnecting
items). Unverified: the Trial form's fields, two teams sharing a website, support.plaid.com
(blocked here). Plaid tests (381) and ruff pass.
Files: templates/plaid_sync/{guide,link,item_confirm_disconnect}.html,
apps/plaid_sync/tests/test_guide.py, docs/{decisions,roadmap,progress}.md
Next: your friend waits for Plaid's Trial review; your walk-through and screenshots stay open.

## 2026-12-02: Issues log and the Plaid data freshness milestone
Changed: Added docs/issues.md (entry format, Open and Resolved) with ISSUE-1 (BMO Item failing
at Plaid since 2026-11-02), ISSUE-2 (stale Plaid balances recorded as today's) and ISSUE-3 (a
friend's Trial plan waiting on Plaid's review). The SessionStart hook now lists open issues;
CLAUDE.md (Memory, After every task, Where knowledge goes), the code-reviewer agent and the
merge-task skill refer to it. Roadmap: Milestone 14, Plaid data freshness (last update time from
/item/get's last successful and failed update to catch Items failing behind 200 OK answers,
bank-wide status from /institutions/get_by_id, no stale balances as today's, optional refresh
button after asking). The setup guide gained "If a bank's data looks out of date" (Item
Debugger, don't relink, import meanwhile).
Files: docs/{issues,roadmap,decisions,progress}.md, CLAUDE.md, .claude/settings.json,
.claude/agents/code-reviewer.md, .claude/skills/merge-task/SKILL.md,
templates/plaid_sync/guide.html, apps/plaid_sync/tests/test_guide.py
Next: Milestone 14 task 1 when you want it built.

## 2026-12-02: Plaid Items that aren't updating (Milestone 14 task 1)
Changed: `client.get_update_status` (/item/get) runs on each sync after /accounts/get and saves
the last successful and failed update for transactions and investments (PlaidItem, migration
0007); a failed /item/get never fails the sync. `is_not_updating` / `not_updating()`: a failure
newer than the last success, or no success for 3 days. A warning banner on every page (the same
one query as the reconnect banner; not for Items needing a reconnect) links the Item Debugger
and the guide's "out of date" section; Bank connections and account pages show a "Not updating"
badge and when Plaid last updated the bank. Checked in Chromium (no CSP or console errors) and
against real Sandbox. As you asked, I skipped the full suite and ran only the Plaid and banking
tests (530 pass), ruff and preflight.
Files: apps/plaid_sync/{client,models,sync,context_processors}.py, migrations/0007,
templates/{base,plaid_sync/connections,banking/account_detail}.html,
apps/plaid_sync/tests/{conftest,test_client,test_update_status}.py,
docs/{architecture,decisions,issues,roadmap,progress}.md
Next: Milestone 14 task 2 (bank-wide outages from /institutions/get_by_id).

## 2026-12-02: Bank-wide outages from Plaid's institution status
Changed: `client.get_institution_status` calls /institutions/get_by_id with include_status
(free). When a sync leaves an Item not updating, `sync._check_institution` looks its bank up at
most once a day per user and institution and saves the transaction-update success rate, status
and refresh interval on all the user's Items at that bank (migration 0008). The not-updating
banner and Bank connections say "Plaid reports that only N% of its updates from this bank are
succeeding for everyone ... not your login" when the rate is under 80%, Plaid says
DEGRADED/DOWN or the interval is DELAYED/STOPPED (report at most 2 days old). Unreachable
retries next sync; a refusal counts as the day's check. Fixed on the way: a sync now refreshes
those fields before saving, so the cron's preloaded copy can't undo a sibling's save. Real
Sandbox checked (First Platypus 0.862 HEALTHY NORMAL, not flagged). Tests: plaid_sync and
banking (557 pass), ruff, preflight; the full suite was skipped at the user's request. No
browser check: text-only change in existing banners, covered by rendered-page tests.
Files: apps/plaid_sync/{client,models,sync}.py, migrations/0008_institution_status.py,
templates/base.html, templates/plaid_sync/{connections,guide}.html, tests
(test_institution_status.py, test_client.py, conftest.py), docs
Next: Milestone 14 task 3: stop recording stale balances.

## 2026-12-02: Stop recording stale Plaid balances (fixes ISSUE-2)
Changed: `balances.record_balances` dates each `/accounts/get` balance by
`balances_as_of(item)`: the local date of Plaid's last successful update (transactions, else
investments), the link date when Plaid reports only failures, today when it has reported
nothing. It skips a balance older than the account's newest snapshot and never replaces a
hand-entered one saved after Plaid's update (or when Plaid's time is unknown); a same-day Plaid
snapshot is still replaced. When `/item/get` fails, the sync re-reads the stored update times
instead of the cron's preloaded copy. Holdings are still dated today (task covers balances;
noted in the decision). Rows saved as today's before the fix stay. No migration, no UI change.
Tests: new test_stale_balances.py (a failing Item, recovery, manual entries, no times, failures
only, investments-only, /item/get failing); plaid_sync, banking and cross-user tests (662 pass),
ruff, preflight. The full suite was skipped at the user's request.
Files: apps/plaid_sync/{balances,sync}.py, apps/plaid_sync/tests/test_stale_balances.py,
docs/{architecture,decisions,issues,roadmap,progress}.md
Next: Milestone 14 task 4 (optional "Ask the bank now", ask first).

## 2026-12-03: Plan feature: portfolio showcase
Changed: Planned Milestone 15, a public page for employers with screenshots and user-story
videos, plus a blurb and link for your website. Your answers: a separate public showcase
repository with GitHub Pages (this repo stays private), a made-up demo account for every capture
(you don't need to sign in), and the name Copia. Spec in docs/features/portfolio-showcase.md;
decision logged. No application code.
Files: docs/features/portfolio-showcase.md, docs/{roadmap,decisions,progress}.md
Next: Milestone 15 task 1 (seed_demo). Open question: rename the header from "Budget" to Copia
before the captures (task 6).

## 2026-12-04: The app is called Copia
Changed: Renamed the brand from "Budget" to Copia in the sidebar and signed-out header, the
default and all 115 page titles, the 500 page, Plaid Link's client name, the authenticator
issuer (old entries keep their label and still work) and the "name your key" examples in the AI
key guides. "Budget" table columns stay. Tests: brand and title on a signed-in and a signed-out
page, Plaid and TOTP names; checked in Chromium (no console errors).
Files: templates/ (base.html, 500.html, page titles, ai/partials/guide_{groq,anthropic}.html),
apps/plaid_sync/client.py, config/settings/base.py, apps/core/tests/test_layout.py,
docs/{architecture,decisions,roadmap,progress}.md
Next: Milestone 15 task 1 (seed_demo).

## 2026-12-04: Demo data (seed_demo)
Changed: DEBUG-only `manage.py seed_demo [--reset] [--hold-back-samples]` creates demo@example.com
(password copia-demo-2026): Alex, a Waterloo co-op student, with BMO chequing, a CIBC Visa,
Wealthsimple Cash, a BMO US dollar account and a TFSA; 7 to 11 months of fake statements dated
from today, imported month by month through create_batch/confirm_group (CSV, and a Wealthsimple
PDF for the current month), rules learned from the review picks, a Rent label; daily, weekly
and monthly budgets with carry-forward and to-savings rollover, three funds and an emergency
fund goal, school/co-op/school terms with co-op, TA and OSAP income, bills, a New York trip,
holdings, TFSA/RRSP room. This month's chequing, Visa and Wealthsimple PDF statements are written
to scripts/showcase/samples/ (gitignored) for the import video. Fixed the savings-rate good-news
card for months with a negative rate (ISSUE-4); logged ISSUE-5 (PDF bank detection). 24 tests;
Home, budgets, funds, goals, accounts, returns, Trends, plan, terms, runway and contributions
pages checked in Chromium with no errors.
Files: apps/core/demo/, apps/core/management/commands/seed_demo.py, apps/core/tests/test_seed_demo.py,
apps/insights/cards.py, .gitignore, docs
Next: Milestone 15 task 2, the screenshot capture script.


## 2026-12-04: Showcase screenshots (capture script)
Changed: `scripts/showcase/capture.py` (Python Playwright 1.63.0, pinned in requirements-dev)
signs in the demo user and saves 22 PNGs at deviceScaleFactor 2 to the gitignored
scripts/showcase/out/ with manifest.json/.md captions: Home, budgets, terms, net worth and Trends
in light and dark, funds, goals, plan, runway, transactions, contribution room, an imported CIBC
month, the TFSA page, an AI chat answer and a co-op job proposal (Cloudflare, rejected after the
shot), Plaid Link's institution picker in Sandbox and Bank connections after a real Sandbox link.
`--prepare --reset` recreates the demo and seeds the dev keys. `privacy.py` refuses any shot whose
text or HTML shows a dev key's value, another email or a 7+ digit run (it caught Plaid's
analytics DSN, now treated as a URL, not an email). Key choices: last month for month charts,
chart animation and the AI labelling run off in the capture browser only, full-page shots by
widening the window, Plaid last and a guard against other shots while a bank is linked. Logged
ISSUE-6 (Plaid Link's inline-style CSP console error). 23 tests.
Files: scripts/showcase/{capture,privacy,manifest}.py, tests/test_showcase.py,
requirements-dev.txt, .gitignore, CLAUDE.md, docs
Next: Milestone 15 task 3, the user-story videos (run `capture.py --prepare --reset` first: the
demo now has the Sandbox bank linked).

## 2026-12-04: Showcase user-story videos
Changed: `scripts/showcase/record.py` records the spec's five stories (start-of-term import,
can I spend this, where's my money, got a co-op job with a confirmed AI proposal, linking a bank
in Plaid Sandbox) plus a 9 s silent dashboard loop, at 1280x800 from Chrome's screencast with a
cursor dot, click ripple and in-page caption band; `video.py` cuts waits (AI answer, Plaid
Link's loading and spinners, offscreen sync) by timeline segments and encodes H.264 yuv420p
+faststart MP4s with a poster (CRF raised until under 5 MB, 2 MB for the loop). It resets the demo
itself (import story on held-back samples, Plaid last, fresh at the end), runs the privacy check
at every pause, and retakes the co-op story from a fresh demo when the chat flags a number the AI
made up. Per your note, no video shows an error or failed state: the Plaid story ends on the
linked accounts instead of a provoked reconnect, and every video was checked at 2 fps. Sizes:
0.3 to 2.3 MB, 29 to 51 s. 43 showcase tests.
Files: scripts/showcase/{record,video}.py, tests/test_showcase_video.py, docs
Next: Milestone 15, the Showcase page (videos in scripts/showcase/out/videos/, run
`.venv/bin/python scripts/showcase/record.py` with the dev server up to remake them).

## 2026-12-04: Showcase page built locally, waiting on the repository
Changed: Wrote the showcase site as a local git repo at /home/user/copia-showcase (branch main,
one commit, no remote): `index.html` (hero with the dashboard loop, the five story videos,
twelve feature screenshots with dark variants, an inline SVG architecture diagram, security and
privacy, stack, numbers, four engineering highlights, footer linking adamcraigprice.vercel.app,
"code available on request"), `style.css`, `README.md` and `media/` (WebP screenshots, MP4s and
posters, about 9 MB). Checked in Chromium at 390px and 1440px in light and dark: no console
errors, no broken media, no sideways scroll, reduced motion shows the poster. Numbers counted
today: 3,923 tests, 10 apps, 48 models, 13 milestones and 99 roadmap tasks, 30 proposal kinds,
17 read tools, 9 scanner kinds, 8 cron jobs, 3 releases. The roadmap task stays open: this
session can't create GitHub repositories.
Files: docs/decisions.md, docs/features/portfolio-showcase.md, docs/progress.md
Next: once you create `adamcraigprice/copia-showcase`, the main session pushes the local repo
and ticks the task; then the website blurb.

## 2026-12-04: Website blurb
Changed: Wrote the Copia blurb for the Projects section of adamcraigprice.vercel.app in the
shape of its existing cards (title, subtitle, a 34-word description, tech line, one link), plus
a one-line, a short (~50 words) and a long (~120 words) version, all linking to the Pages URL.
Facts (Django 6.1, Vercel + Neon, no workers and the 300 s budget, 3,923 tests) from
architecture.md and the showcase page's counts.
Files: docs/features/portfolio-showcase-blurb.md, docs/{roadmap,progress}.md
Next: you create `adamcraigprice/copia-showcase`; then I push the site from
/home/user/copia-showcase and tick the Showcase page task.

## 2026-12-10: Showcase page pushed
Changed: You created `adamcraigprice/copia-showcase` (public). Attached it to the session and
pushed the local site (commit 8477398: index.html, style.css, README.md, media/) to its main
branch. Footer wording confirmed; no mention of how it was built, at your request. Turning on
GitHub Pages isn't allowed through this session's GitHub access, so that step is yours.
Files: docs/{roadmap,progress}.md (the site lives in the copia-showcase repository)
Next: yours: Settings, Pages, deploy from branch `main`, folder `/`; then check
https://adamcraigprice.github.io/copia-showcase/ and add the blurb to your website.

## 2026-12-10: Showcase copy in your own voice
Changed: Rewrote the showcase page, its README and the website blurb in first person as a
student describing their own project: why you built it (co-op and school-term income, apps that
assumed a steady paycheque), plain wording, no slogan lines, no dashes. Facts and numbers
unchanged. Checked in Chromium at 1440px and 390px (no console errors, no sideways scroll).
Pushed to copia-showcase main.
Files: copia-showcase index.html and README.md, docs/features/portfolio-showcase-blurb.md,
docs/progress.md
Next: yours: turn on GitHub Pages, read the page, add the card to your website.

## 2026-12-13: Release v1.3
Changed: /ship of Milestone 14 (Plaid data freshness: "not updating" warnings from /item/get,
Plaid's bank-wide status, balances dated by Plaid's last update, which fixes ISSUE-2), the
sign-in lockout fixes, the Copia rename and Milestone 15's dev tooling (seed_demo, showcase
capture and recording). Release review: nothing critical or high; fixed the two mediums at your
request ("not updating" now counts from Plaid's last /item/get answer, migration plaid_sync
0009; seed_demo and the capture script only run on a local database, reading Vercel's flag
through settings); the lows are ISSUE-7 to ISSUE-9. Checks: 3,933 tests pass, preflight OK,
ruff clean, no missing migrations, `check --deploy` clean (stand-in production values),
CRON_SECRET rejection tests pass with production settings, collectstatic with the production
storage and the Vercel build script pass. No README. Migrations that run in the build:
plaid_sync 0007, 0008, 0009. Skills check: add-activity-parser, add-chart and add-plaid-call are
stale (waiting on your answer); the other seven match the code.
Files: apps/plaid_sync/{models,sync}.py, apps/core/demo/guard.py, seed_demo, capture.py,
config/settings/base.py, tests, docs
Next: after the deploy, open the live site: BMO should show the "not updating" banner once a
sync has run; delete BMO's flat Plaid balance rows from 7 to 12 December if you like.

## 2026-12-22: OpenCode Go and Connect your AI
Changed: OpenCode Go is a fourth AI provider (your own key, checked on Go's model list; calls
go to Go's OpenAI-compatible endpoint with a `copia/1.0` User-Agent and an opaque
`x-opencode-session`), offering only its zero-retention models: GLM-5.4 and GLM-5.3 Flash by
default, plus Kimi K3, Qwen4 Max, MiniMax M4 and MiniMax M3.1 Flash. No DeepSeek, never a
fallback. AI settings now lists your connected providers and has one "Connect your AI" button:
a provider dropdown, the key, and Cloudflare's account ID only when Cloudflare is picked. The
no-training wording, the seed command, preflight and .env.example know OPENCODE_API_KEY.
Migration ai 0013 (choices only). Model IDs not checked live (no key here, opencode.ai not
reachable from this session). Two sinking-fund AI tests that failed on main too are fixed
(ISSUE-10: the fund's start-date default now looks the date up on each call, migration
budgets 0005). Release review: nothing critical; a Go 403 now marks the key invalid only when
its body names the key or subscription.
Files: apps/ai/{routing,keycheck,gateway,services,forms,views,urls,data_rules,models}.py,
apps/ai/providers/, templates/ai/{settings,key_connect}.html, guide_opencode_go.html,
static/js/ai_connect.js, tests, docs
Next: you save your Go key and run `check_ai_models`; merge and deploy once you say yes.

## 2026-12-22: Release v1.4
Changed: /ship of Milestone 16 (OpenCode Go as a fourth AI provider, zero-retention models
only; one "Connect your AI" dropdown on AI settings) and ISSUE-10. Release review: nothing
critical; the high (ISSUE-10's first fix depended on test order) and the 403 medium are fixed;
Go's bare 429s (no reset time, so no pacing) are left for later. Checks: 3,967 tests pass,
preflight OK, ruff clean, no missing migrations, `check --deploy` clean (stand-in production
values), CRON_SECRET rejection tests pass. Migrations that run in the build: ai 0013, budgets
0005 (choices and a default only). Skills: none stale. Model IDs and Go's endpoints not checked
live.
Files: docs/progress.md
Next: save your Go key on AI settings and run `check_ai_models`, or try a chat on Go.

## 2026-12-24: Milestone 17, Everyday Copia
Changed: went through the app as you'd use it every day, listed the pain points in
docs/features/everyday-copia.md and fixed them. Statements: drop any bank's file on any page, it
finds its account, updates the balance (undo takes it back), and Import says which dates to
download for a bank Plaid can't read. Home opens with how you're doing, an ask box, coming up and the
latest transactions. The assistant: Ctrl K palette, ask buttons, follow-ups, `add_transaction`.
Transactions: one search box ("coffee over $5 last month"). Phones: tables read as lists, Copia
installs as an app. ISSUE-5, 7, 8, 9 fixed, 11 to 14 found and fixed. Migration that runs in the
build: imports 0009 (new columns and choices only). No new dependency.
You looked at the before/after summary
and kept all eight changes; deployed as v1.5. Not checked: live AI (no key or network here), files
from your real banks, a real phone.
Files: apps/{imports,insights,ai,transactions,core,plaid_sync,users}/, static/, templates/, docs/
Next: the three "Yours" tasks in Milestone 17 (real bank files first), then /ship.

## 2026-12-24: Release v1.5
Changed: /ship of Milestone 17 (Everyday Copia). Release review: nothing critical; 4 high (all in
the statement import, ISSUE-15) and 8 medium fixed, with tests that failed before each fix, and
all but one of the lows; you approved fixing them before the deploy. What changed for you: a
statement match that isn't certain asks you to check, and an account learns its last 4 digits when
you confirm an import, not when you upload it. Left open: ISSUE-16 (the sign of an overpaid card's
balance). Checks: 4,235 tests pass, preflight OK, ruff clean, no missing migrations,
`check --deploy` clean (stand-in production values), CRON_SECRET rejection tests pass, 63 pages in
Chromium on desktop and phone with no errors, and the deploy rehearsed on Postgres (v1.4 can
still import on the new schema, so a rollback is safe). Migrations that run in the build: imports
0009 to 0011 (new columns only). Skills: none stale. Not checked live: the AI, files from your
real banks, a real phone.
Files: apps/{imports,transactions,insights,planning,ai,users,core}/, static/, templates/, docs/
Next: the three "Yours" tasks in Milestone 17, a real bank file first.

## 2026-12-24: AI that sets itself up, and transfers between your own accounts (Milestone 18)
Changed: your notes on v1.5 (ISSUE-17, 18, 19). Every task uses the best model your key offers; AI
settings lists saved keys with one press to switch and a button to add each other one; models per task
are on an Advanced page. -500 in one account and +500 in another are found, asked about in one place
and marked in one press; the next ones with the same two sides link by themselves, and none are
suggested as pay. "My e-transfers from BMO to CIBC" takes two AI calls instead of failing. "Add
opencodego key" is answered at once by the app with a button. Checks: 4,401 tests pass,
preflight OK, ruff clean, no missing migrations, `check --deploy` clean (stand-in values), 64 pages in
Chromium on desktop and a dark phone with no errors, and marking transfers, reaching the key
form from the chat and pasting a fake key tried in the browser. Not checked: a live AI (no key or
network here), the order of OpenCode Go's models. Migrations that run in the build: ai 0014,
transactions 0008 (a new column and a new table).
Files: apps/ai/{apphelp,connections,routing,chat,suggestions,kinds}, apps/transactions/transfers.py,
apps/banking/lookup.py, templates/{ai,transactions}/, docs/
Next: /ship when you say so (production still runs v1.5), then your to-do in Milestone 18.

## 2026-12-25: Used like a real person (Milestone 19)
Changed: your swarm brief. Four testers used Copia as a newcomer, a power user, someone on a phone with a
bad connection and someone who only talks to the assistant; fixers fixed what they found and each fix was
tried again. 125 tickets in `.swarm/issues/` (15 serious), summed up in ISSUE-20: 114 fixed and
confirmed, 8 fixed but waiting for a live AI answer, 3 waiting for your word. What you'll notice: Save works
once and keeps your typing on a bad signal, numbers agree on every page, "no, 16" corrects the card, the
assistant names your goals and accounts, Back closes it on a phone, and a big import takes about a second.
Logged decisions refined, none reversed (dated 2026-12-25). Checks: 4,829 tests pass, 4,231 of them on
Postgres too, preflight OK, ruff clean, no missing migrations, `check --deploy` clean (stand-in values), 129
pages in Chromium on desktop and on a dark phone with no errors, and the upgrade from v1.5 rehearsed on
Postgres (going back works). AI spend on your key: $2.75 of the $10. Not checked: Safari, a real phone,
the assistant's wording since the fixes. Home takes 159 queries, up from 127 (0.2 s here), since budgets
count what was carried in. Migration that runs in the build, besides Milestone 18's: imports 0012 (one new
column).
Files: apps/, static/, templates/, config/formats/, .swarm/, docs/
Next: your five answers and the live check (Milestone 19), then /ship.

## 2026-12-25: Release v1.6
Changed: your five yeses (Milestone 19), then /ship of Milestones 18 and 19. (1) Nothing says "over plan"
until the plan covers half of the spending, (2) no monthly summary for a first part month, (3) a goal
started late in the month asks it for a share only, (4) Cash is a choice when adding a purchase, (5) the AI
limit starts at 3,000,000 tokens, and yours goes up if you never changed it. Release review: nothing
critical; 4 serious and 14 smaller problems, all fixed (tickets 903 to 925): a goal's name typed on its card
could reach the AI, forms couldn't be sent on iOS 15 or older, a file uploaded to a second account copied
its balance there, and a pasted first or last line that couldn't be read disappeared. Checks: 4,981 tests
pass, 1,786 of them on Postgres too, preflight OK, ruff clean, no missing migrations, `check --deploy` clean
(stand-in production values), CRON_SECRET rejection tests pass, 135 pages in Chromium on desktop and on a
dark phone with no errors, and the upgrade from v1.5 rehearsed on Postgres (v1.5 can still import on the new
schema, so a rollback is safe, except that it can't delete a transaction you've marked "Not a transfer").
Migrations that run in the build: ai 0014 and 0015, imports 0012, transactions 0008. Skills: none stale.
Not checked: the assistant's answers from a real model since the fixes, Safari, a real iOS 15 phone, your
real bank files.
Files: apps/, static/, templates/, tests/test_browser.py, .swarm/, docs/
Next: the live check of the assistant after Dec 26, 12:39 p.m. Toronto (Milestone 19), then ten minutes on
your phone.

## 2026-12-28: Live check of the assistant (Milestone 19)
Changed: asked a real model (GLM-5.4 on OpenCode Go, your key, demo data) the questions behind the eight
tickets still waiting: all pass, and the figures match the database. No account name, goal name, email or key
was in anything sent. It found three problems, fixed and tried live again: after "no, 16" the assistant said
the replaced $14.50 card was still waiting (ISSUE-926); a check-in and a monthly summary counted a budget an
earlier overspend had used up as on track (ISSUE-927); three eval cases expected the wrong day (ISSUE-928).
Cost: $0.30, so $3.05 in all since the test loop began. Checks: 4,990 tests pass, ruff clean, no missing
migrations, preflight OK. Live: 18 chat messages, 2 check-ins, 3 monthly summaries, 5 eval runs.
Not checked: the monthly summary's new line with a real model (tests only); Safari and a real phone; any model but GLM-5.4.
Files: apps/ai/chat.py, apps/ai/proposals.py, apps/ai/evals/cases.json, apps/budgets/summary.py,
apps/insights/checkins.py, apps/insights/summaries.py, .swarm/, docs/
Next: /ship when you say so (production runs v1.6 without these fixes), then ten minutes on your phone.

## 2026-12-28: Release v1.6.1
Changed: /ship of the live check's three fixes (ISSUE-926 to 928 in `.swarm/issues/`): the assistant says which
card a correction replaces, a budget an earlier overspend used up isn't counted as on track, and the eval
expects the right days. Release review: nothing critical or high; one medium and two low, logged as ISSUE-21
(v1.6 does the same) and ISSUE-22 (new, and rarer than the wrong sentence it replaces). Checks: 4,990 tests pass, preflight OK, ruff clean, no missing
migrations, `check --deploy` clean (stand-in production values), CRON_SECRET rejection tests pass. No
migrations, no new settings or packages, so going back to v1.6 is safe. Skills: none touched by these changes.
Not checked: Safari, a real phone, your real bank files.
Files: docs/
Next: ISSUE-21 (one line and a test), then ten minutes on your phone.

## 2026-12-28: The two leftovers from the v1.6.1 review
Changed: (1) a refund no longer puts a used-up budget back "on track" in check-ins and monthly summaries
(ISSUE-21); (2) if you confirm the old card while a correction is still being answered, the new card says so
above Confirm and warns that confirming both adds a second purchase (ISSUE-22). Checks: 5,009 tests pass, ruff
clean, no missing migrations, preflight OK, the card tried in Chromium at phone size with fake AI answers.
Not checked: with a real model (no AI calls were made), Safari.
Files: apps/ai/chat.py, apps/ai/proposals.py, apps/ai/kinds/, apps/budgets/summary.py,
apps/insights/checkins.py, .swarm/, docs/
Next: /ship when you say so (production runs v1.6.1 without these two), then ten minutes on your phone.

## 2026-12-29: Release v1.6.2
Changed: /ship of the two leftovers from v1.6.1 (ISSUE-21, ISSUE-22). Release review: nothing critical or high;
2 medium and 4 low, logged as ISSUE-23 and ISSUE-24. Some of ISSUE-23 is new wording that can be wrong in rare
cases; no change is saved without Confirm. Checks: 5,009 tests pass, preflight OK, ruff clean, no missing
migrations, `check --deploy` clean (stand-in production values), CRON_SECRET rejection tests pass. No
migrations, no new settings or packages, so going back to v1.6.1 is safe. Skills: none touched.
Not checked: with a real model since v1.6.1, Safari, a real phone, your real bank files.
Files: docs/
Next: ISSUE-23 (1) and (2), your call on ISSUE-24, then ten minutes on your phone.
