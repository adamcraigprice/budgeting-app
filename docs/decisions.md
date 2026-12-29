# Decisions

<!-- Every real choice and why. Newest at the bottom. Never delete an entry;
     if a decision changes, add a new entry that says what it replaces.

Entry format:

## YYYY-MM-DD: short title
Decision: what was chosen.
Why: the reason.
Alternatives: what else was considered.
-->

## 2026-10-22: Stack: Django 6.1 + DRF + HTMX/Alpine + Chart.js
Decision: Django 6.1 with Django REST Framework, server-rendered templates with HTMX and Alpine.js,
Chart.js for graphs, Python 3.13, all dependency versions pinned.
Why: Your choice. One language, built-in auth/ORM/admin, no SPA build step, a good fit for a solo
project. PyPI on 2026-10-22: Django 6.1.2, and DRF 3.18 and allauth 65.20 support Django 6.1.
Vercel runs Python 3.12-3.14.
Alternatives: React SPA + API (more moving parts); FastAPI (less built in).

## 2026-10-22: Hosting: Vercel Hobby + Neon free Postgres (replaces Render from the brainstorm)
Decision: Deploy free on Vercel Hobby (Python runtime) with Neon free Postgres in production. SQLite
locally and in cloud sessions.
Why: Render's free tier sleeps (missed webhooks and syncs) and deletes free Postgres after 30 days.
Vercel Hobby + Neon free are permanent and free, and Hobby's personal-use rule fits this app.
Alternatives: Render Starter web service (~US$7/mo) + paid Postgres (~US$6/mo); Render free tier.

## 2026-10-22: No background worker (replaces Django-Q2)
Decision: No Django-Q2 and no always-on worker. Work runs inside requests with a time budget,
triggered by user actions, HTMX requests fired on page load, Plaid webhooks and one daily Vercel
cron. Long work is idempotent and resumable.
Why: Serverless has no worker process, and Vercel Hobby only allows daily crons.
Alternatives: Django-Q2 with the ORM broker on a paid worker; Django 6's built-in tasks framework
(still needs a separate worker backend).

## 2026-10-22: Plaid sync triggers
Decision: Sync from the daily cron, Plaid webhooks, a "Sync now" button, and a sync-if-stale (>24h)
HTMX request that the dashboard fires after login, so login itself stays fast. The cursor is saved
after every page so any trigger can resume.
Why: Covers missed webhooks and the once-a-day cron without a worker.
Alternatives: syncing inside the login request (slow logins); webhooks only (fragile in dev).

## 2026-10-22: Daily cron endpoint
Decision: A single `/cron/daily/` endpoint that requires `Authorization: Bearer <CRON_SECRET>`
(constant-time compare; Vercel sends it automatically). It runs the registered jobs for each user
whose work is due (Plaid sync, weekly check-in, monthly summary, FX rates, purging stale import
rows) within a time budget.
Why: Hobby crons run once a day (anywhere within the hour), only on production deployments, and
aren't retried.
Alternatives: several cron entries; an external scheduler calling the endpoint.

## 2026-10-22: Neon connection settings and migrations
Decision: `DATABASE_URL` is Neon's pooled URL with sslmode=require, CONN_MAX_AGE=0 and
DISABLE_SERVER_SIDE_CURSORS=True. Migrations use `DIRECT_DATABASE_URL`, run from my machine or a
production-only build step, never at request time. DatabaseCache in production.
Why: Neon's pooler is PgBouncer in transaction mode (no server-side cursors or session state).
Serverless instances shouldn't hold connections. The cache must be shared across instances so
allauth's rate limits work.
Alternatives: direct connections only (risk of running out of connections); LocMemCache (one per
instance).

## 2026-10-22: Statement import in memory, one file per request
Decision: One file per request (max 4 MB); a multi-file upload is sent one file at a time into a
single review. Only MemoryFileUploadHandler is used and parsing happens inside the request. File
bytes are never stored, only a SHA-256. Raw row text is encrypted and purged on commit or discard
(after 7 days if left pending).
Why: Vercel caps request bodies at 4.5 MB, has a read-only filesystem and a 300s limit, and
statements must never touch disk.
Alternatives: Vercel Blob uploads (stores files, extra service); background parsing (no worker).

## 2026-10-22: Config, secrets and preflight
Decision: django-environ reads environment variables, from `.env` locally (never read, printed or
committed by Claude). `.env.example` is committed. Settings are split into
base/local/production/test. Preflight reports SKIP instead of FAIL for a missing `.env` when the
required variables already come from the environment (Vercel, cloud sessions).
Why: One source of config that works locally, in cloud sessions and on Vercel.
Alternatives: python-dotenv (django-environ also parses database and email URLs); one settings file
with DEBUG branches.

## 2026-10-22: Auth: allauth, TOTP, axes, invite-only
Decision: django-allauth email login (console backend in dev, SMTP via EMAIL_URL in production),
optional TOTP 2FA with recovery codes through allauth MFA, django-axes throttling, a 30-minute idle
session timeout, and signup by invite link only.
Why: Your requirements. Invite-only keeps strangers out of an app that holds financial data.
Alternatives: open signup with email verification; django-two-factor-auth.

## 2026-10-22: Custom user model, ready for a shared login
Decision: A custom User (UUID primary key, unique email, no username) from the first migration. A
future shared login across my apps would plug into allauth as an OpenID Connect provider.
Why: Swapping Django's user model later is painful, and UUIDs aren't guessable and map cleanly to
an external identity.
Alternatives: Django's default User with a username.

## 2026-10-22: Field encryption in-house with MultiFernet
Decision: An `EncryptedTextField` built on cryptography's MultiFernet, using `FIELD_ENCRYPTION_KEY`
(comma-separated; the first key encrypts), plus an HMAC blind index for lookups and dedupe.
Rotation uses a management command. Encrypted: account names, last-4, notes, Plaid credentials and
access tokens, LLM keys, raw transaction descriptions, raw import text, chat messages and LLM call
logs.
Why: About 50 lines we control. The existing packages are stale (django-encrypted-model-fields,
last release 2022) or derive their keys from SECRET_KEY.
Alternatives: django-fernet-encrypted-fields; django-encrypted-model-fields; pgcrypto (not on
SQLite).

## 2026-10-22: Operator trust model
Decision: One server key encrypts sensitive fields, so I (the operator) could technically decrypt
friends' data. Amounts, dates and cleaned merchant names stay plaintext so they can be queried. The
Django admin registers only users and invites, and a privacy note tells friends this.
Why: Protects backups and leaked database copies while syncs, cron jobs and AI still work without
the user present.
Alternatives: per-user keys derived from passwords (hidden from the operator, but background syncs
break and a forgotten password loses the data).

## 2026-10-22: User scoping, services and audit
Decision: An OwnedModel base with `for_user()`, scoped view mixins (other users' objects return 404),
and a services layer that records AuditEvents with actor user, ai or system. A cross-user test
enumerates every URL pattern, so an endpoint without a case fails the suite.
Why: Your hard requirement. Forgetting to scope becomes a test failure.
Alternatives: a schema or database per user (overkill); Postgres row-level security (not on SQLite).

## 2026-10-22: Plaid: bring-your-own keys, read-only products
Decision: Each user stores their own Plaid client_id and secret per environment, encrypted, with
only the last 4 shown. Every call uses the owner's credentials. Production code has no global key;
the `.env` Sandbox keys are only for preflight and the dev seeding command. Products are
Transactions and Investments (balances come from `/accounts/get`, which Plaid doesn't bill; the
Balance product's `/accounts/balance/get` isn't used). Link asks for 730 days of history, country CA.
Why: Your requirements, so my keys are never shared. Plaid's default history is 90 days, and it
can't be extended without re-linking.
Alternatives: one shared Plaid account (I'd pay for, and could see, friends' connections).

## 2026-10-22: Plaid Trial plan limits
Decision: Reconnect with Link update mode, never remove-and-relink. The setup guide explains the
10-Item cap, sends users to the Trial plan form (dashboard.plaid.com/trial-plan, not the paid
Production request), gives the website and use-case text to enter, and keeps manual import as the
fallback (Pay-as-you-go is the paid alternative).
Why: Plaid's free Trial plan (US/CA teams created on or after 2026-04-15) gives real data for up to
10 Items, and removing an Item doesn't free a slot (Plaid docs, account/billing, checked
2026-12-01). It uses a questionnaire meant for non-business users and needs no company profile,
security questionnaire or use-case selection; the dashboard shows a review of 2-3 business days,
during which the Production secret isn't available. Older teams get Limited Production instead.
Upgrading starts monthly billing for Items linked during the trial. Whether two teams may list the
same website isn't covered by Plaid's docs.
Alternatives: none needed; Sandbox and manual import stay fully supported.

## 2026-10-22: Plaid webhook verification
Decision: Verify every webhook: ES256 JWT in `Plaid-Verification`; key fetched by `kid` with the
item owner's credentials (the unverified body is used only to find the item) and cached; recent
`iat`; SHA-256 of the raw body must match `request_body_sha256`. Unverified webhooks are ignored.
ngrok is used in dev.
Why: The endpoint is public, and verification proves Plaid sent it.
Alternatives: a secret token in the webhook URL (weaker).

## 2026-10-22: Currency: CAD budgets, USD accounts converted
Decision: Budgets are in CAD. Every account, balance, holding and transaction stores a currency code.
USD amounts (mainly investments) are shown in USD plus CAD, and totals are CAD using the Bank of
Canada daily rate (or the nearest earlier date). Registered contributions convert at the rate on
the contribution date.
Why: I hold USD accounts. The Bank of Canada Valet API is free, official and needs no key, and CRA
values contributions in CAD.
Alternatives: a commercial FX API (keys and limits); CAD only (totals would be wrong).

## 2026-10-22: Investments depth
Decision: Track balances, contributions, and a holdings snapshot for Plaid-linked accounts (for
allocation). Manual investment accounts are balance-only. Returns tracking moves to Later ideas.
Why: That covers net worth and contribution room. Returns are wanted, but not a priority.
Alternatives: full portfolio and returns tracking in v1.

## 2026-10-22: Account types extended
Decision: chequing, savings, credit card, line of credit, loan, TFSA, FHSA, RRSP, non-registered
investment, other. They're grouped as cash, registered, non-registered or debt.
Why: OSAP, a car loan or a mortgage after graduation fit without a migration.
Alternatives: only the seven types from the brainstorm.

## 2026-10-22: Periods and timezone defaults
Decision: Weeks start Monday, months are calendar months, and the timezone is America/Toronto. All
three are per-user settings.
Why: Sensible Canadian defaults that friends can change.
Alternatives: months aligned to pay periods (could be added later as a setting).

## 2026-10-22: AI: provider-agnostic gateway with your own keys (replaces "Claude API with tool use")
Decision: One gateway in front of Groq (default) and Cloudflare Workers AI, both through the openai
SDK's OpenAI-compatible API, and Anthropic (optional, paid) through the anthropic SDK. Every user,
me included, pastes their own key per provider: validated, encrypted, last 4 shown, rotatable,
deletable. Production code has no global key. The redaction scanner, per-user token caps, logging
and tool-call validation run in the gateway for every provider.
Why: Free by default, and I never pay for anyone else's usage. One place enforces the privacy rules.
Alternatives: my Anthropic key shared with per-user caps (I'd pay for friends).

## 2026-10-22: Only LLM providers that don't train on prompts
Decision: Never use LLM providers or tiers whose terms allow training on prompts (for example the
Gemini free tier, Mistral's Experiment plan, unvetted OpenRouter free models). Approved, checked
2026-10-22: Groq (its Services Agreement bars training on inputs and outputs, and zero data
retention can be turned on in Data Controls), Cloudflare Workers AI (its privacy page says customer
content isn't used for training), and the Anthropic API (commercial terms, no training on API data).
Approved 2026-12-22: OpenCode Go, for only the models its Go page lists with 0 days of retention
(see "OpenCode Go, zero-retention models only"). This rule is shown on the AI settings page. Re-check whenever terms change.
Why: Financial data shouldn't train anyone's model, even after redaction.
Alternatives: none.

## 2026-10-22: AI model routing per task
Decision: `apps/ai/routing.py` maps each task to a size and each provider to a model per size.
Large (chat, proposals, scenarios, summaries): Groq `openai/gpt-oss-120b` or
`llama-3.3-70b-versatile`, Cloudflare `@cf/openai/gpt-oss-120b`, Anthropic `claude-opus-5-5`.
Small (categorization, merchant cleanup): Groq `llama-3.1-8b-instant`, a Cloudflare 8B instruct
model, Anthropic `claude-haiku-5-5`. Users can override per task in their settings. Model IDs get
checked against each provider's model list in Milestone 3, and the eval picks between candidates.
Why: Your defaults, changeable in one file.
Alternatives: one model for everything (slower, and uses up free-tier limits faster).

## 2026-10-22: AI only proposes, the user confirms
Decision: The LLM never writes to the database. Propose tools with strict JSON Schemas create pending
AIProposals, which Django validates and previews with numbers computed in Python. Nothing applies
until the user confirms. Invalid or incomplete tool calls are rejected with a clear message, never
guessed. No tool can delete data or move money. All math is in Python. A compact per-user
FinancialProfile is the chat context, and merchant text is treated as untrusted input.
Why: Your requirements. Requiring confirmation is what defends against prompt injection.
Alternatives: letting the model write directly (unsafe).

## 2026-10-22: AI data rules
Decision: The LLM may see: transaction date, cleaned merchant name, amount, category, aggregated
totals and budgets. It must never see: account, card, transit or institution numbers; names,
addresses, emails or phone numbers; Plaid tokens or keys; statement files, headers or footers.
Cleanup and redaction run before any prompt is built. The gateway's scanner blocks any match and
logs an alert, and the redacted payload is logged for audit.
Why: Your hard requirements, shown word for word on the AI settings page.
Alternatives: none.

## 2026-10-22: AI rate limits and caps
Decision: On a 429, back off (respecting retry-after, within the request's time budget). Queue
categorization into batches that resume on the next import, page load or cron, and show "AI limit
reached, try later". Each task has a per-request max_tokens, and each user has a monthly token cap.
The app is fully usable with AI off or limited.
Why: Free tiers have per-organization limits (for example Groq's free tier: about 30 requests a
minute plus daily caps).
Alternatives: none.

## 2026-10-22: AI eval harness
Decision: 10 realistic natural-language updates with expected proposals live in `apps/ai/evals/`.
`manage.py ai_eval --provider --model` runs them against any provider using dev-only keys from the
environment. They're excluded from the normal test run, and an offline test checks the expected
answers against the schemas.
Why: To compare quality when switching providers or models.
Alternatives: manual spot checks.

## 2026-10-22: Vendored frontend assets and built-in CSP
Decision: HTMX, Alpine and Chart.js are copied into `static/vendor/` at pinned versions. Django's
built-in CSP (new in 6.0) allows only our own scripts, plus cdn.plaid.com for Plaid Link.
Why: A strict CSP for a financial app, with no third-party CDN at runtime. Plaid requires Link to
load from its own CDN.
Alternatives: CDN script tags; the django-csp package (not needed on Django 6).

## 2026-10-22: Testing and tooling
Decision: pytest + pytest-django, with ruff for lint and formatting. External APIs sit behind thin
client modules that tests replace with fakes. Tests never use the network, except the opt-in eval.
Why: Parametrized tests suit the cross-user matrix and the leak tests, and offline runs are fast.
Alternatives: Django's unittest runner; black + flake8.

## 2026-10-22: Streamed export, re-authenticated delete
Decision: Data export streams a zip (StreamingHttpResponse), which isn't limited by Vercel's 4.5 MB
response cap. Delete requires password + TOTP and revokes Plaid items and stored keys.
Why: Vercel's body limits, and PIPEDA.
Alternatives: emailing an export link (needs file storage).

## 2026-10-22: Server key vs bring-your-own keys (clarifies "Operator trust model")
Decision: "No global key" means no shared Plaid or LLM API credentials: every Plaid and LLM call is
made with the owning user's own keys. The server key (`FIELD_ENCRYPTION_KEY`) is an encryption key
for data at rest, not an API key. It can't call Plaid or an LLM and bills no one. It also encrypts
each user's Plaid secret, access tokens and LLM keys, so I (the operator) could technically decrypt
and use them. The privacy note says so, and the setup guides suggest keys that can be revoked at the
provider, plus a monthly spend limit on paid Anthropic keys.
Why: The daily cron, webhooks and summaries decrypt the owner's keys while they're logged out, which
the server-key model allows and password-derived keys wouldn't. The plan audit found "no global key"
and "one server key" reading like a contradiction.
Alternatives: per-user keys derived from passwords (rejected in Q2).

## 2026-10-22: Enforcing no global keys (refines "AI eval harness")
Decision: A test fails if app code or settings read `PLAID_*`, `GROQ_API_KEY`, `CLOUDFLARE_*` or
`ANTHROPIC_API_KEY`. Only `scripts/preflight.sh` and the DEBUG-only `seed_dev_credentials` command
read them, and the command stores them as my dev user's own encrypted keys. `manage.py ai_eval`
refuses to run unless DEBUG and calls the gateway as that dev user, so it never reads a key from the
environment itself.
Why: Nothing enforced the rule. An eval that read keys from the environment would also have to
bypass the gateway and its provider-import guard, or give the gateway a global-key path.
Alternatives: code review only; a DEBUG-only gateway path that takes an environment key.

## 2026-10-22: Daily cron skeleton in Milestone 1
Decision: `/cron/daily/` is built in Milestone 1 with its constant-time CRON_SECRET check, job
registry, TimeBudget and rejection test. When CRON_SECRET is unset it rejects every request. Its
first job purges pending import rows older than 7 days. Milestone 2 adds the Plaid sync and FX jobs,
and Milestone 6 re-runs the test with production settings.
Why: /ship requires the rejection test, which couldn't exist before Milestone 2 (the roadmap only
listed it in Milestone 6). The purge job belongs with the imports it cleans up after.
Alternatives: treating the /ship cron check as not applicable until Milestone 2.

## 2026-10-22: USD transactions in CAD budgets
Decision: Until the Milestone 2 FX task, budgets and charts count CAD rows only and say that USD
rows are left out. From then on, USD transactions count in CAD budgets and charts at the Bank of
Canada rate on the transaction date (or the nearest earlier one).
Why: USD accounts exist from Milestone 1, and adding USD and CAD amounts together would be wrong.
The plan said how USD balances convert, but not USD spending.
Alternatives: moving FX into Milestone 1 (more MVP scope for accounts that are mostly investments);
separate budgets per currency.

## 2026-10-22: AI suggestions apply only when accepted
Decision: AI category suggestions, and tidier merchant names from the small model, never apply on
their own. On an import they appear on the review screen and apply when the batch is confirmed. For
rows already saved (Plaid syncs, earlier imports) they show as suggestions to accept one at a time
or all at once; until then the row keeps its category or stays uncategorized. The model gets only
the cleaned merchant name, date, amount and category, never a raw description. Accepted merchant
names become merchant rules.
Why: "The AI only proposes, the user confirms" covers categories too, and the plan never said how
AI categories reach synced rows. Q3 named merchant cleanup as a small-model task, but no roadmap
task covered it.
Alternatives: auto-applying AI categories, marked as AI and undoable (fewer clicks, but the AI would
change data without confirmation).

## 2026-10-22: Redaction scanner alerts
Decision: A blocked call is saved as an `LLMCallLog` with status blocked and the pattern type, never
the matched text. The user sees it on the AI activity page, and the server log gets one line with
the user ID, task and pattern type only.
Why: The brainstorm says a match "logs an alert" without saying where, and there's no worker or
email to send one.
Alternatives: emailing me on every block (needs SMTP early and puts metadata in email).

## 2026-10-22: Rotating Plaid keys
Decision: Saving a new secret for the same client_id keeps the linked items. Switching to a
different client_id first revokes the old items with the old keys, then the user links again.
Deleting keys revokes every item.
Why: Access tokens belong to the Plaid team (client_id) that created them, so they stop working with
another team's keys. A new secret for the same team doesn't affect them, so revoking on every
rotation would force needless re-linking.
Alternatives: revoking items on every rotation, as the brainstorm's wording could be read.

## 2026-10-22: Wealthsimple on Plaid unconfirmed
Decision: Wealthsimple is import-only (CSV in Milestone 1, PDF in Milestone 3) unless the
Milestone 2 Link task finds it in Plaid's institution search for Canada.
Why: Neither the planning session nor this audit could confirm that Plaid supports it. The planning
questions said this assumption would be logged, and it wasn't.
Alternatives: none needed; import covers it either way.

## 2026-10-22: django-axes on Django 6.1
Decision: Keep django-axes, and test it on Django 6.1 in the auth task. If it breaks, use allauth's
built-in login rate limits (`ACCOUNT_RATE_LIMITS`, on the shared DatabaseCache in production).
Why: PyPI on 2026-10-22: django-axes 8.3.1 (February 2026) lists Django up to 6.0, while allauth
65.20.1 lists 6.1. The planning session noticed this but didn't log it.
Alternatives: pinning Django 6.0.

## 2026-10-22: First invite before the invite screen
Decision: Until the Milestone 6 invite screen, a `create_invite` management command prints a
one-time invite link. That's how my own account gets created.
Why: Invite-only signup needs a first invite.
Alternatives: `createsuperuser` for my everyday account (a staff account for daily use).

## 2026-10-22: Delete re-auth when 2FA is off (refines "Streamed export, re-authenticated delete")
Decision: Deleting everything asks for the password, plus a TOTP code when 2FA is on.
Why: 2FA is optional, so "password + TOTP" can't apply to everyone.
Alternatives: making 2FA mandatory (the brainstorm chose optional); requiring 2FA setup before a
delete.

## 2026-10-22: E-transfer names never stored in plaintext
Decision: From Milestone 1, an e-transfer's cleaned merchant is "E-transfer (sent)" or "E-transfer
(received)", and the counterparty's name stays only in the encrypted raw description. Milestone 3's
user labels (e.g. "Rent") match the counterparty through a blind index.
Why: Cleaned merchant names are plaintext under the server-key model, and e-transfer counterparties
are people.
Alternatives: waiting for the Milestone 3 cleanup and backfill (names would sit in plaintext until
then).

## 2026-10-22: Re-imported statement files
Decision: A statement whose SHA-256 matches an earlier import, to any account, is flagged on the
review screen. Row-level duplicate checks stay within one account; matching rows across accounts is
transfer matching.
Why: The brainstorm asks for duplicate detection "across overlapping statement periods and
accounts". Comparing rows across accounts would flag real purchases of the same amount on the same
day.
Alternatives: row-level duplicate matching across all accounts.

## 2026-10-22: Venv setup on session start, preflight details
Decision: `scripts/setup_venv.sh` creates `.venv` with uv and installs the requirements files only
when their hash changes. A SessionStart hook runs it every session, and a CLAUDE.md rule covers
sessions where the hook didn't run. Pip is called as `.venv/bin/python -m pip`, because ensurepip in
a uv-made venv only installs `pip3`. In preflight an unreachable provider is SKIP, not FAIL, and a
provider with only some of its variables set is FAIL. Pinned `pytest` and `ruff` in
`requirements-dev.txt` now, so the preflight tests run before the project skeleton task.
Why: Cloud sessions start with a fresh clone and no `.env` or venv. A rule alone relies on Claude
remembering it; the hook doesn't. A restricted network shouldn't block /build, but a half-set key
is a real mistake.
Alternatives: CLAUDE.md rule only; creating the venv inside preflight (a gate shouldn't change
the machine); unreachable as FAIL.

## 2026-10-23: Alpine CSP build, htmx 2, vendored from npm
Decision: Vendor `@alpinejs/csp` 3.17.4 (not standard Alpine), htmx 2.0.11 (not 4.0) and Chart.js
4.5.1, fetched from the npm registry by `scripts/vendor_assets.sh`, which checks each tarball's
sha512 and records file SHA-256s in `static/vendor/VERSIONS.md`. Source maps a file references are
vendored with it.
Why: Your approval. Standard Alpine evaluates attributes as code and would need `unsafe-eval` in the
strict CSP. htmx 4.0 is a two-month-old rewrite; 2.x is maintained. Chart.js 4.6.1 came out the day
of the task. CDNs are blocked in cloud sessions, and npm's integrity hashes prove the files are the
published ones. Production collectstatic fails on a missing source map.
Alternatives: standard Alpine with `unsafe-eval`; downloading from a CDN by hand; stripping
`sourceMappingURL` comments (the files would no longer match upstream).

## 2026-10-23: Skeleton details
Decision: Emails are lowercased in full on every save, so the unique constraint is effectively
case-insensitive. Email goes through Django 6.1's `MAILERS` setting. `config/wsgi.py` defaults to
production settings and `manage.py` to local. Ruff (line length 100) skips generated migrations.
Runtime requirements hold only what the code uses; DRF, allauth and cryptography arrive with the
tasks that need them.
Why: `Alice@x.com` and `alice@x.com` must not become two accounts. `EMAIL_BACKEND` is deprecated in
Django 6.1. Vercel serves `application` from wsgi.py, so forgetting the variable must not fall back
to DEBUG-capable settings. Generated migrations would fail lint and format on every makemigrations.
Alternatives: a `Lower("email")` unique constraint (allauth also lowercases, so lowercasing on save
is enough); `EMAIL_BACKEND` (warns now, removed in Django 2028); pinning every planned package now.

## 2026-10-23: Auth details (refines "Auth: allauth, TOTP, axes, invite-only")
Decision: django-axes 8.3.1 stays: it works on Django 6.1 in tests. Axes locks out after 5 failures
per email + IP for 15 minutes; allauth's failed-login limit is reduced to per IP only (10/min).
Email verification is mandatory. Invites aren't tied to an email: opening the link stores the
invite in the session, signup is open only while that invite is usable, and redeeming is a
conditional update in the same transaction as the new user. `LoginRequiredMiddleware` makes every
view private unless marked `@login_not_required`. The admin login is wrapped in allauth's
`secure_admin_login`, and `apps.users` (last in INSTALLED_APPS) unregisters every admin model but
User and Invite. Production email is SMTP from a required `EMAIL_URL`; lockouts and rate limits read
the client IP from `X-Real-IP` in production.
Why: Your approval of the plan. allauth's default per-email limit would let a stranger lock you out
from everywhere. A forgotten `@login_required` is a data leak, a forgotten exemption is only a
redirect. Django's admin login would skip 2FA. Django 6.1's `check --deploy` fails on a console
mailer. Vercel overwrites `X-Real-IP`, so it can't be spoofed (to confirm in Milestone 6).
Alternatives: allauth rate limits only; invites bound to an email; `@login_required` per view;
optional email verification.

## 2026-10-23: MFA secrets encrypted with core.crypto
Decision: allauth stores TOTP secrets and recovery-code seeds unencrypted unless its MFA adapter
encrypts them, so `EncryptedMFAAdapter` uses a new `apps/core/crypto.py` (MultiFernet over
`FIELD_ENCRYPTION_KEY`, first key encrypts). `cryptography` 50.0.2 is pinned now, and
`FIELD_ENCRYPTION_KEY` is required by base settings. The Security foundation's encrypted field and
key rotation command build on the same helpers, and rotation must re-encrypt MFA data too.
Why: A TOTP secret in a database dump is a working second factor.
Alternatives: waiting for the Security foundation task (secrets stored in plaintext until then).

## 2026-10-23: Blind-index key and security foundation details (refines "Field encryption in-house with MultiFernet")
Decision: Blind indexes are HMAC-SHA256 under a separate required `BLIND_INDEX_KEY` (32+
characters) that is never rotated, with a per-field purpose string so equal values in different
fields don't match. Encrypted fields refuse every lookup but `isnull`. `core.services.update`
reads the "before" values and the owner from the stored row (locked), and a user actor writing
another user's row raises `PermissionDenied`. Audit events record encrypted and blind-index fields
by name only. The cross-user test accepts 405 for a POST to a read-only view. The DRF
`OwnedViewSetMixin` arrives with DRF in the charts task. Core is tested through a test-settings-only
app, `tests/testapp`.
Why: Your approval of the plan. Deriving the HMAC key from `FIELD_ENCRYPTION_KEY` or `SECRET_KEY`
would break every hash on rotation, and e-transfer labels store only the hash. A bound ModelForm
changes the instance before the view calls the service, so an in-memory "before" would hide
every change. Packages arrive with the task that needs them.
Alternatives: HKDF from the Fernet key; installing DRF now just for the mixin; testing core with
the first real models (Manual accounts), which would leave this task untested.

## 2026-10-23: Manual account details
Decision: Debt balances are stored as the positive amount owed (as Plaid and statements show them),
and net worth subtracts the debt group. Accounts are archived, never deleted, until the Milestone 6
data delete. The "other" type counts as cash. Name, institution and notes reject 5+ digits in a row
or a card number in groups of four, pointing at the last-4 field. An account's currency can't change
once it has balances. Recording a balance for a date that already has one replaces it.
Why: Your approval of the plan (debt sign and no delete). A stored negative for debt would disagree
with Plaid's balances and every statement. Catching account numbers at entry keeps them out of the
database, where the Milestone 3 scanner can't reach. Changing currency would mislabel old balances.
Alternatives: negative debt balances; hard delete of accounts; letting "other" form a fifth group.

## 2026-10-23: Categories, merchant rules and manual transfers
Decision: Every new user gets 22 default categories (17 expense, 4 income, Transfer) from a
`post_save` signal on User, audited as the system; `seed_default_categories` fills users with no
categories. Subcategories go one level deep with their parent's kind. A transaction's kind follows
its category, or its sign when uncategorized. Manual entry takes a positive amount plus
spent/received. A refund can sit in an expense category (it reduces that category's spending) or in
Refunds. Merchant rules match the exact merchant_key (casefolded, spaces collapsed); a category the
user picks is never overwritten by a rule, and "apply to others" only moves rows the user didn't
set. Deleting a category moves its transactions and rules to a chosen category or leaves them
uncategorized; a category's kind locks once it has transactions. Manual transfers link two
unpaired rows (opposite amount, same currency, another account, within 5 days) through a one-to-one
self link on both halves. Imported and synced rows keep their date, amount and account.
Why: Your approval of the plan. A signal covers invite signups, `createsuperuser` and the shell
alike. Fuzzy and default rules belong to the import intelligence task. Editing an imported amount
would break dedupe and undo.
Alternatives: seeding in the allauth adapter only (misses other user creation); a signed amount
field; fuzzy merchant matching now; reassigning on delete being mandatory.

## 2026-10-23: Import pipeline details
Decision: BMO parsers are built from BMO's documented CSV layouts (bank account: First Bank Card,
Transaction Type, Date Posted, Transaction Amount, Description; credit card: Item #, Card #,
Transaction Date, Posting Date, Transaction Amount, Description) until a real header is checked.
Layouts are recognised by their header row within the first 20 lines; only the date, amount and
description columns are read, and card columns are never kept. Credit card amounts are flipped
(purchases positive in the file). Files are capped at 4 MB and 3,000 rows. Pending rows are
bulk-created and not audited one by one; the batch is audited on create, confirm, discard and undo,
and each transaction on create and delete. Rows are deleted on confirm or discard, which purges
their raw text. On the review, a category that differs from the rule's suggestion counts as the
user's and teaches the rule (clearing it forgets the rule). The same-file SHA-256 warning ships now,
ahead of task 11. Undo deletes the batch's transactions even if edited, unlinks transfer halves
outside the batch and keeps rules taught on the review.
Why: Your approval of the plan, and your choice to use the known layouts rather than wait for a
sample. Auditing staging rows would double the writes for data deleted within days. The row cap
keeps a confirm well inside Vercel's 300s. The warning is a few lines and prevents importing the
same file twice before duplicate detection lands.
Alternatives: waiting for a sample header; auditing every pending row; a per-row htmx review
(many requests) instead of one form; leaving the file warning to task 11.

## 2026-10-23: Cron job registry and stale import purge (refines "Daily cron endpoint")
Decision: Jobs are per-user functions `job(user, budget)` registered with `@core.cron.register` from
each app's `AppConfig.ready()`. Each runs in its own transaction, and a failure is rolled back,
logged by job name and user ID only, and doesn't stop the run. The endpoint is GET only (what
Vercel's cron sends) and answers counts only. The purge job discards batches still waiting for
review after 7 days (status "discarded", audited as system) rather than deleting only their rows.
Why: One failing user or job shouldn't block everyone else's daily work, and exception text could
carry user data. A batch with no rows left can't be reviewed, so it shouldn't look pending.
Alternatives: a CRON_JOBS settings list; global (all-users) jobs; deleting stale batches outright
(loses the audit trail and the same-file check).

## 2026-10-23: CIBC and Wealthsimple parsers, multi-file review
Decision: CIBC and Wealthsimple parsers are built from their documented CSV layouts until real
headers are checked (CIBC bank and credit card: no header, date, description, debit, credit, and a
masked card column on cards that is never read; Wealthsimple Cash: date, transaction,
description, amount, balance; investment activity: the same plus currency). Headerless files are
recognised only by their first line. Wealthsimple investment imports keep cash movements
(contributions, withdrawals, dividends, interest, fees) and skip buys and sells; there's no
Wealthsimple credit card layout yet. A file whose rows name another currency than the account is
refused. Wealthsimple's person-to-person transfers become "Transfer (sent/received)", like
e-transfers. Files uploaded together share an `ImportGroup` and one review; the page picks several
files with an account each and sends them one request at a time (JSON endpoint), falling back to
one file without JS. Confirm is all files at once in one transaction, capped at 3,000 pending rows
per group; discard and undo stay per file. Existing batches got one group each in a data migration.
Why: Your answers to the plan (known layouts, cash movements only, pick several at once, skip the
Wealthsimple card). Buys and sells only move money inside the account until holdings arrive in
Milestone 2. Sending files one at a time keeps every request under Vercel's 4.5 MB body limit
(see "Statement import in memory, one file per request"). The currency check stops USD rows
landing in a CAD account as CAD. Person-to-person descriptions carry a name, like e-transfers.
Alternatives: waiting for samples; importing trades as investment transactions; an "add another
file" form only; a group ID on the batch with no model; confirming each file separately.

## 2026-10-23: Column mappings for unknown CSV layouts
Decision: A CSV no built-in layout recognises gets a mapping form instead of an error: date
column and format (from a fixed list of 10), description column, amounts as one column (money
out negative or positive) or separate money out and money in columns, and an optional currency
column. A file with a header row is matched later by a blind index of its normalised header
(`ColumnMapping.header_hash`); a file with no header row is mapped too, with column names you
type, and is matched like CIBC's by its first line's shape (column count, and a date and amount
where the mapping expects them). Built-in layouts are always tried first. The file is never
kept between steps: with JS the page holds it and sends it again with the mapping; without JS
it's picked again once. The form shows up to 3 example values per column, identifiers stripped,
and guesses the columns. A mapping is saved only when it reads at least one row (and its rows
pass the currency check), in the same transaction as the batch; mapping the same header again
updates the saved one. Mappings can be listed, edited (columns, format, and for files with no
header row the names) and deleted; imports made with one keep a nullable link to it.
Why: Your answers to the plan (map files with no header row and name their columns; editable
mappings). Statements are never written to disk, so the file has to come back with the
mapping. Hashing the header keeps column names out of an index while still matching. Amount
style is a dropdown, not radios, because several files' mapping forms share the upload page's
form, where same-named radios act as one group (found in the browser check).
Alternatives: refusing files with no header row; delete-only mappings; storing the file
temporarily between steps (breaks the in-memory rule); matching by a plain SHA-256 of the
header; letting a saved mapping win over the built-in layouts.

## 2026-10-23: Import intelligence (refines "Categories, merchant rules and manual transfers" and "Re-imported statement files")
Decision: Imported rows get a category suggestion with a confidence: an exact learned rule
(1.00), a learned rule matching a similar name by whole-word prefix (0.60), or a built-in keyword
rule (0.70) kept in code (`transactions/rules.py`), not as `MerchantRule` rows. Built-in rules
name a default category and do nothing if it was renamed, archived or changed kind. Below 0.80 the
review says "Check", and keeping such a suggestion teaches the exact rule. Duplicates are checked
within one account only (same date and amount, same bank text or merchant, each matched once),
against saved transactions and rows of other files waiting for review, and start unticked.
Transfers are matched when the file is read (opposite amount, same currency, another account,
within 5 days, closest date, a tie matches nothing), shown on the review in the transfer category
and linked on confirm only if the row keeps a transfer category; a row or transaction the user
already put in a non-transfer category (or an exact learned rule did) is never matched. Merchant
cleanup now drops processor prefixes, store numbers, a trailing city from a fixed list and the
province, and title-cases all-caps names; existing rows aren't backfilled (Milestone 3's cleanup
v2 adds the backfill).
Why: Your approval of the plan (teach on keeping a flagged suggestion, pre-selected transfers,
unticked duplicates). Code rules need no seeding for existing users and follow renames safely.
Counting matches keeps two real same-day purchases. Proposing transfers on the review keeps
"the user confirms" without an extra checkbox per row.
Alternatives: default rules stored as `MerchantRule` rows per user; linking transfers at confirm
with nothing shown first; ticked duplicates with a warning; fuzzy (edit-distance) merchant
matching.

## 2026-10-23: Budget details
Decision: One CAD budget per expense category (a parent's budget includes its subcategories),
with a period, a start date (default today) and an optional end date. Every view lists every
budget active in that period; a budget for another period length is converted through its daily
rate times the viewed period's days (weeks are 7 days, a month is 12/365 of a year) and marked
"≈". Spending is net of refunds in the category, from CAD expense rows only. Editing an amount
applies to every period, past ones included. Archived categories keep their budget (labelled);
deleting a category deletes its budget; a budgeted category's kind can't change. The overview
opens on this month. `rollover_mode` and `RolloverEntry` wait for rollover (Milestone 5).
Why: Your approval of the plan. The plan said a month converts to weeks as × 12 ÷ 52, but then
a $5 daily budget showed as $35.10 a week; a daily rate keeps day and week exact and uses the real
length of the month on screen. Per-period history belongs with rollover, which stores what was
budgeted each period.
Alternatives: each view showing only budgets of that period; converting through a year
(× 12 ÷ 52); counting gross spending without refunds; several budgets per category over time.

## 2026-10-24: Every finished task merges into main
Decision: After each task's commit, the merge-task skill re-runs tests, ruff and preflight,
merges main into the branch, pushes, opens a PR into main and merges it with a merge commit,
then fast-forwards the branch to main. It runs from CLAUDE.md's "After every task" list, because
the framework /build skill can't be edited. Releases, tags and deploys stay with /ship.
Why: You asked for every task completion to be pushed and merged automatically. Merge commits
keep one commit per task, like the earlier merged PRs, and need no force-push.
Alternatives: squash merges; merging only at /ship; one long-lived branch with PRs merged by hand.
Note: there is no GitHub CI, so the local gate is the only check. Once Vercel deploys from main
(Milestone 6), merging means deploying without /ship's review, so revisit this then.

## 2026-10-24: Charts dashboard details (refines "Blind-index key and security foundation details")
Decision: The dashboard replaces the home page at `/`. It shows one month (this month by default,
with previous/next) as a donut of spending by top-level category, plus monthly spending by
category (line or stacked bar, with a toggle) and income vs expenses for the 12 months ending with
that month. The over-time chart draws the top 8 categories and groups the rest as "Everything
else", because "Other" is a default category. Spending is counted as on the budgets page (net
expense rows, subcategories rolled into their parent, CAD only). A category with more refunds
than spending in the month is left out of the donut. The numbers come from three read-only DRF
`APIView`s under `/insights/api/` (session auth, `IsAuthenticated`, JSON renderer only, amounts
as strings), and each chart has a server-rendered table under it. DRF 3.18.3 is pinned.
`OwnedViewSetMixin` waits for the first DRF viewset over a model, since these aggregate views
have no model queryset to scope.
Why: Your approval of the plan. The browsable API's page would need inline scripts that the CSP
blocks. Floats never hold money, and the tables keep the numbers readable without JS. An unused
mixin would have no caller to test it against.
Alternatives: a separate `/insights/` page next to a bare home page; embedding the JSON with
`json_script` instead of API views; plain `JsonResponse` views without DRF; building the mixin now.

## 2026-10-24: UI design pass before Plaid
Decision: A UI design pass is the first task of Milestone 2: one self-hosted stylesheet, a clean
layout with grouped navigation (Overview, Money, Planning, and an account menu), responsive with
a mobile menu, light and dark themes, and consistent components on every page, allauth's
included. Its plan picks between our own CSS and a vendored minimal base and logs the choice.
Why: You asked for a pretty, uncluttered UI with organized navigation, and nothing on the roadmap
covered it (the Milestone 6 hardening pass only reviews CSP, headers and error pages). Doing it
before Milestone 2 means the Plaid, net worth and later pages are built in the new layout instead
of being restyled afterwards.
Alternatives: at the end of Milestone 1 (already finished); with the Milestone 6 deploy (every
page built before then would need restyling).

## 2026-10-24: Own stylesheet, sidebar navigation and a theme cookie (refines "UI design pass before Plaid")
Decision: The app has one hand-written stylesheet, `static/css/app.css`, with no CSS framework
and system fonts. Colours are `light-dark()` tokens, so the device's setting picks light or dark,
and the account menu's System/Light/Dark buttons save a `theme` cookie that base.html turns into
`<html data-theme>`. Navigation is a left sidebar with group headings (Overview, Money, Planning),
defined once in `core.navigation.NAV`. It collapses behind a Menu button under 900px, and the
account menu sits at the bottom of the sidebar. A test checks every colour pair for WCAG AA
contrast in both themes and fails on inline styles or scripts in any template.
Why: Your approval of the plan. The templates were already semantic, so a mostly classless
stylesheet styles them with little markup change, and a vendored base (Pico, ~80 KB) would bring
its own nav, dropdown and theme conventions to override and one more pin to maintain. A cookie
read by the server sets the theme before the first paint without an inline script (the CSP
forbids one) and works without JS. A sidebar leaves room for the pages Milestones 2-5 add (net
worth, Plaid, AI chat, goals) without crowding.
Alternatives: vendoring Pico CSS or simple.css; following the device's theme only; a theme saved
in localStorage (needs an inline script to avoid a flash); a top bar with one dropdown per group.

## 2026-10-24: Plaid credentials behaviour (refines "Plaid: bring-your-own keys" and "Rotating Plaid keys")
Decision: Each user saves at most one set of keys per environment (Sandbox, Production) on a Bank
connections page under Money. Plaid checks keys with /institutions/get before anything is stored,
and keys it rejects are never saved. `sandbox_only` means Production keys that Plaid answered with
`UNAUTHORIZED_ENVIRONMENT` (the team has no Production access yet): they're saved with a warning,
and "Check again" switches them to connected once Plaid grants access. When revoking an item on a
rotation or delete, a Plaid refusal (the item is already gone, or the keys were revoked in the
dashboard) deletes the item here and the audit event records Plaid's error code; when Plaid can't
be reached the action stops with "try again", and items already revoked stay deleted. A minimal
`PlaidItem` (credentials, item_id, encrypted access token, institution, status) exists now so
rotation and delete revoke real rows; the Link task extends it. Neither key is ever rendered
back into a page, not even after a rejected save, and only the last 4 characters are shown.
Why: Your approval of the plan. Storing keys Plaid rejects would only fail later, at Link time.
Keeping Production keys that wait for access saves re-entering them. A refusal from Plaid leaves
nothing to revoke from here, while an outage might, so only the outage blocks.
Alternatives: storing invalid keys with a status; refusing Production keys without access;
blocking delete until every revoke succeeds; building PlaidItem only in the Link task (rotation
and delete would have had nothing to revoke or test).

## 2026-10-24: plaid-python 45.0.0
Decision: Plaid calls go through plaid-python, pinned at 45.0.0, wrapped in
`plaid_sync/client.py` (10 s timeout, one retry). The client passes the standard
`HTTPS_PROXY`/`NO_PROXY` variables to plaid-python, which otherwise ignores them.
Why: The official SDK, already named in the architecture. 46.0.0 was 5 days old, so this pins the
release before it. Honouring the proxy variables lets cloud sessions reach Plaid's Sandbox, and
they're unset on Vercel.
Alternatives: calling Plaid's JSON API directly with urllib (less code to pin, but we'd maintain
the request and error types ourselves).

## 2026-10-24: Plaid Link flow (refines "Plaid: bring-your-own keys" and "Plaid credentials behaviour")
Decision: Link runs from a page per set of connected keys. The link token asks for Transactions,
with Investments as an optional product (added where the bank offers it; Link doesn't fail where
it doesn't), country CA, 730 days, the user's UUID as `client_user_id`, and our webhook URL
(`APP_BASE_URL` + `/plaid/webhook/`) only when the base URL is https. The page's GET never calls
Plaid; its JS posts for the token and then the public token. The item is saved in its own
transaction straight after the exchange, before its accounts are fetched, and "Load accounts"
retries if `/accounts/get` fails. Every Plaid account in CAD or USD becomes an Account (source
plaid) mapped from Plaid's type and subtype (RRIF/LIRA/LRSP/LIF and the like as RRSP; RESP, RDSP
and other investment accounts as non-registered; HSA as savings), with identifiers stripped from
names and only an exact 4-digit mask kept; other currencies are skipped and counted. Users can
rename an account or change its type, never its currency. Disconnecting an item (a new per-item
button, or deleting or rotating keys) keeps its accounts and history, unlinked (`SET_NULL`).
No `redirect_uri` yet: desktop Link opens OAuth banks in a popup. Plaid's docs (link/oauth,
checked 2026-12-01) say Canadian institutions don't use OAuth, and that without a redirect URI only
mobile webview browsers fail on OAuth banks; adding one later means every team registers it.
Why: Your approval of the plan. Saving the item first means a later failure can't lose a token
Plaid already counts against the Trial plan's 10 Items. Keeping history on disconnect means
rotating keys or revoking never deletes transactions.
Alternatives: Investments as a user tick or a required product (fails for banks without it);
cascading account deletion on disconnect; trusting Link's client-side metadata for accounts.

## 2026-10-24: Plaid Link's CSP on its own page only (refines "Vendored frontend assets and built-in CSP")
Decision: Only the Link page's response allows Plaid: `script-src` adds
`https://cdn.plaid.com/link/v2/stable/link-initialize.js` and `frame-src` is
`https://cdn.plaid.com/`, built from `SECURE_CSP` at request time. `SECURE_CSP` itself never
names Plaid, and a test checks other pages don't.
Why: Narrower than allowing cdn.plaid.com site-wide, as first planned; no other page needs it.
Alternatives: adding cdn.plaid.com to `SECURE_CSP` for every page.

## 2026-10-24: Wealthsimple is on Plaid (replaces "Wealthsimple on Plaid unconfirmed")
Decision: Wealthsimple can be linked through Plaid as well as imported. `/institutions/search`
(CA) with your Sandbox keys lists "Wealthsimple (Canada)" (`ins_118273`) with transactions and
investments among its products. CSV (and later PDF) import stays as the fallback.
Why: The check the earlier entry asked for found it. It's unproven with a real Wealthsimple
login until Production access, so import stays supported.
Alternatives: keeping Wealthsimple import-only.

## 2026-10-24: Transactions sync (refines "Plaid sync triggers" and "Import intelligence")
Decision: Each `/transactions/sync` page is applied and its cursor saved in one transaction, with
rows matched by Plaid's transaction ID so applying a page twice is harmless. The run restarts
once from where it began when Plaid reports a mutation during pagination. Amounts are read from
Plaid's JSON as Decimal, not through plaid-python's float models. A posted transaction takes over
its pending row in place, keeping the user's category, merchant and notes; modified rows keep
them too. Categories come from an exact learned rule first, then Plaid's personal finance
category mapped to a default category, then a learned rule for a similar name or a keyword rule.
Plaid's "transfer" never categorizes an e-transfer or a transfer between people. With no review
step, sync links a transfer itself (as rule, so the user can unmark it) only when one half looks
like a transfer (Plaid says so, or it's in a transfer category), neither half was settled by the
user in another category, and each half is the other's one closest match. Pending rows count in
budgets and charts. Triggers so far: Sync now per institution (120s) and a sync-if-stale request
from the dashboard (60s: older than 24 hours, or every 10 minutes while Plaid's history is still
arriving). The cron job comes with webhooks.
Why: Your approval of the plan. Saving per page keeps every trigger resumable inside Vercel's
limit. Matching opposite amounts alone links a purchase and an unrelated refund, which imports
can afford only because the review shows it first. Requiring a mutual match stops a tie on one
side being broken from the other. Rent paid by e-transfer is spending, not a transfer. Money that
has left the account is spent, even before it posts.
Alternatives: linking any unique opposite amount as imports do; never linking synced transfers;
keyword rules above Plaid's category; counting posted rows only; floats rounded to cents.

## 2026-10-24: Balances and investments (refines "Investments depth" and "Currency: CAD budgets, USD accounts converted")
Decision: Balances come from Plaid's cached `/accounts/get` on every sync, not the billed
real-time `/accounts/balance/get`: `current`, or `available` only for cash accounts (for debt it's
available credit). Investment activity is its own `InvestmentTransaction` model, not
`Transaction` rows, so buys, sells and contributions never touch the transactions list, budgets
or charts. A contribution is a Plaid cash row of subtype contribution or deposit into a TFSA,
FHSA or RRSP; transfers from another institution aren't. Securities are per user. Holdings keep
their own currency (a CAD account can hold USD securities) and are snapshotted once per day,
replaced by a later refresh that day. Investment transactions are read by date range: 730 days
first, then from a week before the last full read, saved by Plaid's ID. Sync never adds new
accounts; Load accounts does.
Why: Your approval of the defaults. Cached balances are free with Transactions and fresh enough
for daily net worth. Keeping investment activity apart avoids every budget and chart having to
exclude it. Plaid's investments endpoint has no cursor, so idempotent saves plus a date that only
advances after a full range keep it resumable.
Alternatives: real-time balances; investment rows as `Transaction`s with `is_contribution`;
shared securities across users; holdings only on change.

## 2026-10-24: Plaid webhooks and the Plaid cron job (refines "Plaid webhook verification" and "Daily cron endpoint")
Decision: `POST /plaid/webhook/` verifies with PyJWT 2.15.1 (on the `cryptography` already
pinned): ES256 only, the key fetched by `kid` with the item owner's keys and cached an hour per
environment (a retired key refused), `iat` at most 5 minutes old and 1 minute ahead, and the
body's SHA-256 compared in constant time. Anything unverified (unknown item, inactive owner, bad
token) gets the same bare 400 and isn't stored. Only verified webhooks become `WebhookEvent`s
(type and codes, never the body), so the planned `verified` field was dropped; events are purged
after 90 days. New-data webhooks set `sync_requested_at` and try a 6-second sync (Plaid waits about
10); what doesn't fit stays requested and the dashboard or cron finishes it. Item webhooks set
the status (login_required, error, pending_expiration with the consent expiry, revoked, ok on
LOGIN_REPAIRED), and a working sync no longer resets pending_expiration or revoked to ok. The
`plaid_sync` cron job syncs items not synced in 12 hours or requested, and cron jobs can register
with `atomic=False` to commit their own steps.
Why: Your approval of the plan. A vetted JWT library is safer than hand-rolled ES256 signature
handling. Wrapping a sync in the cron's one transaction would turn its per-page commits into
savepoints, so a timeout would lose everything and Neon's PgBouncer would hold a transaction for
minutes. Vercel's cron drifts within its hour, so a 24-hour threshold would skip items every
other day. Storing unverified webhooks would let anyone fill the database.
Alternatives: verifying ES256 by hand with `cryptography`; storing unverified events with
`verified=False`; webhooks that only flag items (no immediate sync); the cron reusing the 24-hour
threshold.

## 2026-10-24: Reconnecting items (refines "Plaid Trial plan limits")
Decision: Items whose status is login_required, pending_expiration or revoked, or whose consent
ends within 7 days (or already has), get a banner on every signed-in page and a Reconnect page
that opens Link in update mode (the item's access token, no products, the webhook URL when
https). Nothing is exchanged afterwards; the item goes back to ok only once `/accounts/get`
answers with its keys, and is then asked to sync. `error` gets a Reconnect button on Bank
connections but no banner. When Plaid refuses update mode for a revoked item, the page says only
a new link can fix it and points to Disconnect + Link an institution; nothing is removed or
relinked automatically. Update mode's account selection stays off for now.
Why: Your approval of the plan. Update mode keeps the item, its history and its Trial slot.
Checking `/accounts/get` means a closed or failed Link can't mark a broken item healthy. The
7-day window matches Plaid's PENDING_EXPIRATION notice and covers items linked over http, which
get no webhooks. Revoked covers both USER_ACCOUNT_REVOKED (fixable in update mode) and
USER_PERMISSION_REVOKED (may need a new item, confirmed in Plaid's docs on 2026-12-01),
so trying update mode first and explaining a refusal costs nothing.
Alternatives: banner only on the dashboard; trusting Link's onSuccess alone; automatic
remove-and-relink for revoked items; account selection on in update mode.

## 2026-10-24: Plaid vs imported duplicates and merging accounts (refines "Import intelligence" and "Re-imported statement files")
Decision: A Plaid row and an imported row in the same account are one movement when the amount
is equal, the dates are at most 3 days apart and the merchants are similar (same bank text or
merchant key, a shared distinctive word of 4+ letters, or a difflib ratio of 0.6 with generic
words removed); the most similar, then closest, candidate wins and each must be the other's
best. A tie between different rows keeps both; alike rows pair off. Sync merges without a
review: the imported row takes over the Plaid ID (keeping the user's merchant, category and
notes) and stops belonging to its import, unless only the synced row carries the user's input.
Only imported rows are compared, never manual ones. Imports flag Plaid matches on the review
(unticked). A manual account can be merged into a same-currency Plaid account: transactions,
imported files and balances move (Plaid's balance wins a shared date), transfers between the two
are unlinked, repeats are merged and the manual account is archived; refused while files wait
for review. Row-level matching still never crosses accounts.
Why: Your approval of the plan (merge action; keep both on ties). Plaid dates are posting dates
and its merchant names are its own, so the exact import rule misses them; fuzzy matching
(rejected for imports) is narrowed here by the amount, the window and the mutual-best rule.
Milestone 1 statements live in manual accounts that Plaid can't recognise, so the user says
which accounts are the same. A merged row must survive undo, or Plaid's ID would be lost.
Alternatives: same-account dedupe only; flagging ties for review (new field and UI); keeping
the synced row and copying the user's choices onto it; matching manual rows too; automatic
account matching by last 4 digits.

## 2026-10-24: Exchange rates and global cron jobs (refines "Currency: CAD budgets, USD accounts converted", "USD transactions in CAD budgets" and "Daily cron endpoint")
Decision: `core.ExchangeRate` holds the Bank of Canada's FXUSDCAD rate per business day, global and
unaudited, read from Valet with the standard library's `urllib` (no new dependency). The daily
cron gains `register_global` for work that isn't per user; the `fx_rates` job reads from a week
before the newest rate (two years on the first run). Pages fetch missing rates on demand (5s
timeout, each gap asked for at most once an hour, never raising). A date uses its own rate or the
nearest earlier one; each amount rounds half up to the cent before summing. A USD amount with no
rate is left out of budgets and charts and counted on the page; account pages just omit the CAD
equivalent.
Why: Your approval. One global job fetches once per run instead of once per user. On-demand
fetches cover history older than the stored range and the hours before the cron runs. Counting
unconverted rows keeps totals honest when Valet is down.
Alternatives: a per-user job that no-ops after the first user; `requests` or httpx; failing the
page or using the latest rate for every date when a rate is missing; a fixed "current for 3
days" window (tried: it hid rates Valet had already published).

## 2026-10-24: Net worth valuation (refines "Currency: CAD budgets, USD accounts converted" and "Manual account details")
Decision: Net worth on a day uses each included account's newest balance on or before it, and a
USD balance converts at that day's rate (so today's net worth uses today's rate, while the account
list keeps showing each balance at its own date's rate). Archived accounts and accounts not marked
"include in net worth" count nowhere, history included. The over-time graph values the last day
of each of the 12 months (today for this month); an account counts from its first balance, and a
month before any balance is a gap. Allocation is by security type from each investment account's
newest holdings, with manual (balance-only) investment accounts as one "Balance only" slice, so
the donut covers every investment account. The numbers live in `banking/networth.py`; the page
and chart endpoints in `insights`.
Why: Auto-continue defaults that fit the docs (no open product question). Valuing on the day
answers "what is it worth now" and matches how each month-end is valued. Archive means closed;
carrying its last balance forward would count it forever, and we don't record when it was
archived.
Alternatives: converting at the balance's own date (a stale rate for a stale balance); keeping
archived accounts in past months (needs an archive date); allocation from holdings only, leaving
manual investment accounts out.

## 2026-10-24: PDF statements: one generic reader, tuned later from masked layouts
Decision: PDF statements are read by one generic pdfplumber reader (`imports/parsers/pdf.py`,
pdfplumber 0.11.10) that finds the transaction table by its header's column names, drops
everything above it, splits lines into the header's columns by position and hands the lines to
the same parse loop as CSVs, so a table it can't name goes to the existing column-mapping screen.
No per-bank PDF layouts yet; the bank is named from the first page's text. A local
`manage.py pdf_layout` command prints a statement's structure with contents masked, for tuning
against real BMO, CIBC and Wealthsimple statements. A single amount column's sign comes from the
account (flipped for debt accounts), and a missing year from the latest full date on page 1.
Test statements are drawn with reportlab 5.1.0 (dev dependency) instead of committing PDFs.
Why: Your choice. Banks don't publish PDF layouts, and a real statement can't be sent to the
LLM (CLAUDE.md), so this mirrors how the CSV parsers were built and checked later. Reusing the
CSV pipeline keeps one place for detection, mappings, caps and identifier stripping.
Alternatives: building only the masking command and waiting for its output; fake sample PDFs
from you first; camelot or tabula (Java, or heavier dependencies); pdfplumber's own table
finder (needs ruling lines, which many statements don't have).

## 2026-10-25: Credit card PDFs assumed to match chequing (refines "PDF statements: one generic reader")
Decision: The generic PDF reader is confirmed on real BMO, CIBC and Wealthsimple chequing
statements (masked `pdf_layout` output). BMO Mastercard and CIBC Visa statements are assumed to
use the same layout as their bank's chequing statement and aren't checked yet; no card-specific
handling is built beyond the existing debt-account sign flip for a single amount column.
Why: Your choice; you don't want to check credit card statements yet. An unrecognised card
layout still falls back to the column-mapping screen, so nothing is imported wrongly unseen.
Alternatives: checking a card statement of each bank first.


## 2026-10-24: E-transfer labels (refines "E-transfer names never stored in plaintext")
Decision: Your decision. A label is set from an e-transfer's transaction page with a "Label
this person" form (one text field, e.g. "Rent", with the note "Don't type the person's name;
labels are stored in plain text."); the server extracts the counterparty from the encrypted raw
description and stores only its blind index plus the label (`MerchantLabel`). The label
replaces the merchant (just "Rent") on that person's past rows and on future imports and Plaid
syncs. No separate category picker: the label is the merchant, so setting a category once
teaches the merchant rule as today. One label covers money sent to and received from the same
person, Wealthsimple's "Transfer (sent/received)" rows included. A Labels page under Planning
renames or deletes labels and shows how many transactions each covers, never the name.
Deleting a label puts its rows back to "E-transfer (sent/received)" or the matching transfer
wording.
Why: Your answers to the open product questions. Names stay out of plaintext while the user
still gets a readable merchant and learned categories.
Alternatives: a category picker on the label form; per-direction labels; showing a masked name
on the Labels page.

## 2026-10-24: Merchant cleanup v2 and the backfill (refines "Import intelligence")
Decision: Every transaction stores `counterparty_hash` (blind index of the casefolded
counterparty name, purpose `transaction.counterparty`), so labels match and count rows without
decrypting; older rows get it from `backfill_merchants`, and setting a label first fills rows
still on the default wording, so labels work before the backfill runs. No data migration
decrypts rows. A label replaces only the default wording (or the label it renames): a merchant
the user typed stays. Renaming a label copies its learned rule to the new name. Cleanup v2
strips reference/confirmation codes, payee account numbers, masked numbers, phone numbers and
long digit strings from merchant names, drops "BILL PAYMENT" and city codes like TOR; the stored
bank text additionally loses digit groups of 5+ digits split by spaces or dashes (dates kept),
so payee account numbers like "12-3456" aren't stored. The backfill (`manage.py
backfill_merchants`, run from a terminal) compares each merchant with the frozen cleanup v1
(`imports/legacy_cleaning.py`) applied to the stored bank text and rewrites only exact matches;
Plaid-named and user-edited merchants never match, so they stay. It also re-strips stored bank
text, copies learned rules to the new names and prints counts only. Counterparty extraction is
built on fake fixture wording.
Why: Storing the hash per row is the same exposure as `description_hash` and keeps the Labels
counts one query. Decrypting in a migration would tie the production build to the encryption
keys. Comparing against v1 output is the only safe sign a merchant was never edited.
Alternatives: scanning and decrypting every e-transfer whenever a label changes; a RunPython
backfill in the migration; rewriting every row's merchant regardless of edits.

## 2026-10-24: Redaction scanner thresholds (refines "AI data rules" and "Redaction scanner alerts")
Decision: The scanner (`ai/scanner.py`, pure Python, no new dependency) blocks on any of nine
pattern types and is tuned so cleaned prompt content passes: a long digit string is 7+ digits
(Canadian account numbers are 7 to 12), but the integer part of a decimal amount ("1234567.89"),
ISO and day-first dates, and UUIDs don't count. Card numbers need Luhn (a 16-digit run that
fails it is still blocked as a long digit string); a bare 9-digit number is a SIN only when it
passes Luhn and doesn't start with 0 or 8, a 0-led one is an EFT routing number, and a
"SIN"-labelled one blocks regardless. Bare 5-digit US ZIP codes and 5-digit transit numbers
aren't flagged (they look like amounts) unless labelled or written with the institution
("12345-001"). Any 32+ character token with letters and digits, or 24+ hex characters, counts
as a secret (covers Plaid client_id, secret and ids, Cloudflare tokens and Fernet keys).
Space-joined digits block only as groups of 3+ digits totalling 12+, so "Oct 24 2026 1500"
passes. Names and street addresses aren't detected: cleanup and the cleaned-fields-only prompt
builders keep them out. The redacted log copy replaces matches with `[REDACTED:<kind>]`.
Why: The scanner blocks the whole call, so false positives on amounts and dates would make AI
unusable, while everything the AI data rules forbid still has at least one pattern.
Alternatives: blocking any 5+ digit run like the import stripper (would block ordinary amounts
over $9,999); a third-party PII library (heavier, US-focused, doesn't know Canadian formats).

## 2026-10-24: AI data rules wording (extends "AI data rules")
Decision: Your decision: the AI settings page shows these lists word for word (`apps/ai/data_rules.py`,
and a test checks they match this entry).

The AI may see:
- Transactions: date, cleaned merchant name, amount and category.
- Totals and budgets: spending by category and period, budget progress, income and expenses.
- Accounts: type (chequing, credit card, TFSA, …), currency and balance, but never names or numbers.
- Your financial profile: goals, income periods, planned expenses and preferences you've entered.
- The messages you type in the AI chat.

The AI never sees:
- Account, card, transit or institution numbers.
- Names, addresses, emails or phone numbers. Don't type them in chat either; a message that contains one is blocked.
- Plaid tokens or any API keys.
- Statement files, or their headers and footers.

Account balances are allowed. A chat message the redaction scanner flags is blocked, not silently
redacted.
Why: The original allowed list didn't name chat messages, the financial profile or account types,
which the read-only chat and proposals need. You approved this wording before the settings page.
Alternatives: redacting flagged chat text and sending the rest (the user wouldn't know what the AI
saw).

## 2026-10-24: AI settings page and keys (refines "AI: provider-agnostic gateway with your own keys" and "AI model routing per task")
Decision: AI settings live in `apps/ai`: `AISettings` (one per user, made on the first save:
enabled, default false; default provider, Groq; `task_models` picks as "provider:model id") and
`LLMCredential` (one per user per provider: key and Cloudflare account ID encrypted, last 4 shown,
status, validated_at), rather than in a `users.UserSettings` that doesn't exist yet. The page is
`/ai/`, linked from the account menu. A key is checked by listing the provider's models with that
key (Groq `GET /openai/v1/models`, Cloudflare `GET /accounts/<id>/ai/models/search`, Anthropic
`GET /v1/models` with `anthropic-version: 2023-06-01`) through the standard library in
`ai/keycheck.py`: no prompt, no tokens, no provider SDK, and not the gateway (it isn't an LLM
call). 401/403 (and 400/404 for Cloudflare, a wrong account ID) mean rejected and nothing is
saved; no answer, 429 or 5xx means "try again" and nothing is saved. Replacing checks the new key
first and keeps the old one if it fails. AI turns on only with a working key for the default
provider. Deleting that provider's key turns AI off (the app never moves your data to another
provider on its own), and per-task picks of a deleted provider's models go back to the default.
Models are offered only from providers with a working key. Offered models: Groq (checked
against its live model list with your dev key on 2026-10-24) `openai/gpt-oss-120b`,
`qwen/qwen3.8-27b` (large) and `openai/gpt-oss-20b` (small, the new default); Cloudflare and
Anthropic from their documentation (Cloudflare's doc pages weren't reachable from this session;
the gateway task checks both live): Cloudflare
`@cf/openai/gpt-oss-120b`, `@cf/meta/llama-3.3-70b-instruct-fp8-fast`, `@cf/openai/gpt-oss-20b`,
`@cf/meta/llama-3.1-8b-instruct-fast` (the provisional small default); Anthropic
`claude-opus-5-5`, `claude-sonnet-5-5`, `claude-haiku-5-5`. Tasks: category suggestions and
merchant names (small); chat, proposals, scenarios, check-ins and summaries (large). There's no
"check again" yet: the gateway marks a key invalid when the provider refuses it, and Replace fixes it.
Why: Keeps the AI pieces together and matches the Plaid keys pattern (rejected keys are never
stored). A model list call proves the key without spending anything. Turning AI off on delete is
the privacy-safe reading of "the user confirms".
Alternatives: building `UserSettings` now (would also need timezone and week-start work); saving
unchecked keys with a status; switching to another provider's key automatically on delete.

## 2026-10-24: Groq models from the live list (replaces the Groq models in "AI model routing per task")
Decision: Groq's large default stays `openai/gpt-oss-120b`; the small default becomes
`openai/gpt-oss-20b`, and `qwen/qwen3.8-27b` is offered as a second large model.
`llama-3.3-70b-versatile` and `llama-3.1-8b-instant` are dropped.
Why: Groq's live model list (2026-10-24) no longer has either Llama model, so they'd fail. The
routing decision said the IDs would be checked against each provider's list in Milestone 3.
You confirmed it ("keep") after the AI settings task; the AI eval can still compare candidates later.
Alternatives: keeping the Llama IDs until the gateway task (every small-model call would fail).

## 2026-10-24: LLM gateway (refines "AI: provider-agnostic gateway with your own keys", "AI rate limits and caps", "Redaction scanner alerts" and "AI model routing per task")
Decision: `ai.gateway.call(user, task, messages, tools=, max_tokens=, json_output=,
response_schema=, deadline=)` is the only LLM path. Adapters in `apps/ai/providers/` (the only
modules allowed to import an SDK) use openai 3.37.0 for Groq and Cloudflare
(`/client/v4/accounts/<id>/ai/v1`) and anthropic 2.3.0 for Anthropic, each built with the
user's key and an explicit base URL so the SDKs' environment fallbacks (this cloud session sets
`ANTHROPIC_BASE_URL`) never apply, SDK retries off, Anthropic tracing off. Order: AI on, route
(a pick whose provider has no working key falls back to the default provider), per-task
`max_tokens` (categorize and merchant names 2,000; chat and proposals 4,000, the chat 2,000 on
Groq; scenarios and summaries 3,000; reasoning tokens count, so callers may ask for less, never
more), monthly cap
(`AISettings.monthly_token_cap`, default 1,000,000 tokens, 10,000 to 20,000,000, set on the new
AI activity page; checked as used + estimated input + max_tokens), scanner (a block logs an
`LLMCallLog` with the pattern types only and no payload, plus one server log line), send.
429: at most 2 retries, Retry-After or 1s/2s, never a wait over 20s (a daily limit; a caller
may allow longer with `max_wait`, the chat does) or past the caller's `TimeBudget` minus 5s (or
its `reserve`); then "AI limit reached at your provider, try later". A 401/403
marks the key invalid (audited as system). Tool-call arguments and JSON answers are checked by
a small strict schema checker (`ai/schema.py`, closed objects, unknown keywords refused; no
jsonschema dependency). Every call leaves an `LLMCallLog` (redacted payload and response,
encrypted; tokens; latency; status ok/blocked/over_cap/rate_limited/error) and counts in
`AIUsage` per month. Models checked: Groq's live list with the dev key (all three offered, saved
in `apps/ai/tests/fixtures/groq_models.json`); Anthropic's IDs against its models overview (no
key here); Cloudflare's not live (no key, and its docs aren't reachable from this session).
The Cloudflare small default stays `@cf/meta/llama-3.1-8b-instruct-fast`: Cloudflare's
2026-05-08 deprecation notice keeps the -fast variants while retiring the plain 8B, it's a plain
chat-completions model on the OpenAI-compatible endpoint, and it's the cheapest on the free 10,000
neurons a day. `manage.py check_ai_models --email` (DEBUG only) compares routing with each live
list using a user's saved keys. `seed_dev_credentials` now also seeds GROQ_API_KEY,
CLOUDFLARE_ACCOUNT_ID + CLOUDFLARE_API_TOKEN and ANTHROPIC_API_KEY through `ai.services` (each
provider when its variables are set). The no-global-keys test also forbids the SDKs' fallback
names and any environment read under `apps/` outside that command.
Why: One place enforces the AI rules for every provider, and the SDK defaults would otherwise
let a server environment variable choose the key or the host. Llama 8B fast avoids an unverified
bet on gpt-oss-20b behind Cloudflare's chat-completions endpoint.
Alternatives: standard-library HTTP for the calls like `keycheck` (simpler, but goes against the
logged SDK choice); `@cf/openai/gpt-oss-20b` as the Cloudflare small default (same weights as
Groq's, unverified on that endpoint); jsonschema (three more dependencies, one with a Rust
wheel); a per-day request cap on top of the monthly token cap.

## 2026-10-24: Leak tests and the AI's view of stored rows (refines "AI data rules" and "Merchant cleanup v2 and the backfill")
Decision: Prompt builders read stored rows only through `apps/ai/prompt_data.py`
(`transaction`: date, cleaned merchant, amount, currency, category name, for a Transaction or
an ImportRow; `account`: type, currency, latest balance), and the leak tests in `tests/leak/`
check each builder's output and the bytes the real SDKs would send for any scanner kind or a
planted name or street. A new public function in `prompt_data`, or a new function under
`apps/` that calls `ai.gateway.call` (found from the syntax tree), fails the suite until it has
a leak case. Merchant names (imported and Plaid's) now also drop every span the redaction
scanner flags, street addresses (civic number, up to three words, a street type) and
trailing "*", "-" or ","; the stored bank text is unchanged, so dedupe hashes stay the same.
Why: The leak tests found postal codes, emails, street addresses and 32+ character reference
codes reaching merchant names, which the AI sees; the gateway would have blocked most of them,
failing whole AI batches, and street addresses it can't see at all. Dropping exactly what the
scanner flags keeps cleanup and the gateway in step. One module of allowed fields makes "only
cleaned fields" checkable instead of a convention.
Alternatives: leaving merchants alone and relying on the gateway's block (AI batches fail on
one bad row, addresses pass); a separate postal/email stripper in cleanup (would drift from
the scanner); a registry decorator for builders (the syntax-tree check needs no cooperation
from new code).

## 2026-10-24: Processor handles never reach the AI (refines "Leak tests and the AI's view of stored rows")
Decision: Your decision: for person-to-person payment processors whose merchant text can carry a
person's handle (PayPal, Venmo, Square Cash / Cash App, Wise, and similar: Zelle, Apple Cash and
Revolut are included), the AI sees only the processor's name ("PayPal"), never the handle.
`prompt_data.transaction` sends `cleaning.p2p_processor(raw description, merchant)` in place of
the merchant when it finds one (PayPal also by its "PP*" prefix, Cash App also as "SQ *CASH",
Wise as "TRANSFERWISE", "WISE*" or "WISE" first); the merchant shown in the app is unchanged, and
ordinary stores ("Pizza Nova", "SQ *GROUNDS CAFE", "PENNY WISE GROCER") still go through. The AI
is never asked for a tidier name for such a row, so a proposed name can't bring a handle back.
Leak tests: "PAYPAL *JQUINLAN", "VENMO *PRIYARAMAN", "CASH APP*MATEO OKAFOR" and "WISE*JORDAN
QUINLAN" in the fake statements and a Plaid payload.
Why: The leak tests found that cleanup turns "PAYPAL *JQUINLAN" into the merchant "Jquinlan", a
person's handle the scanner can't recognise. PayPal store purchases lose their store name in the
prompt too, which costs only category accuracy.
Alternatives: dropping such rows from AI suggestions entirely; stripping the handle in cleanup
(would change what the app shows).

## 2026-10-24: AI suggestions (refines "AI suggestions apply only when accepted" and "AI rate limits and caps")
Decision: `apps/ai/suggestions.py`. The queue is the rows themselves: import rows waiting for
review with `ImportRow.ai_checked` false, and saved transactions with no `ai.Suggestion`, when
uncategorized or holding only a built-in (rule) or Plaid category below 0.80, never a duplicate,
a transfer match or a linked transfer, and never a user, learned (even a partial 0.60 match) or
AI category: those are the user's rules. A row whose merchant gained an exact learned rule since
is settled without asking, and a row whose fields the scanner flags (a typed merchant) is left
out, so one row can't block a batch. Batches of 20 rows, two gateway calls each on the small
model with strict JSON schemas: `categorize` (prompt_data rows plus the user's expense and income
category names; answers outside the list, an income category for money out or the current
category are dropped) and `merchant_names` (only the merchant, never for a processor row, a
transfer between people or "Unknown"; a name must fit 60 characters, pass the scanner and the
account-number check and differ from the current one). Triggers, all within a time budget: the
review page and the suggestions page and transactions list post to `/ai/suggestions/run/` on
load (htmx, 25 seconds, continuing while each run makes progress), and the daily cron job
`ai_suggestions` (at most 60 seconds per user). A 429 after the gateway's retries or a provider
failure stops the run with the rows still queued; an answer out of shape or a block marks the
batch's rows looked at with nothing suggested; a key, cap or AI-off error stops with its message.
Applying: an import row keeps the rule's category and holds `ai_category` and `ai_merchant_name`
beside it; the review starts on the AI's category (marked AI) and offers the name as a ticked
"Rename to …" box, and only confirming with them accepts them (`confirm_batch` with the form's
picks; a confirm without them keeps the rule's suggestion). Saved rows get a pending `Suggestion`
on the new AI suggestions page (`/ai/suggestions/`, linked from Transactions) with Accept,
Dismiss and Accept all. Accepting sets category source ai and teaches a `MerchantRule` with
source ai, which never replaces a learned rule; an accepted name renames the row and becomes a
`MerchantAlias` (cleaned merchant key to name) that later imports and syncs apply before the
rules, and the page lists aliases with "Stop renaming". A category the user picked since is left
alone. Suggestions themselves aren't audited (they change nothing); accepting is.
Why: "Accepted merchant names become merchant rules" needs a rename that sticks, or every
later import would ask the AI about the same messy name again. Keeping the AI's pick beside the
rule's means a review posted before the AI answered can't turn the rule's suggestion into a
"user pick". No worker: every run fits a request or the cron.
Alternatives: one combined call per batch (but the two tasks have separate model picks in AI
settings); overwriting the import row's category with the AI's; storing renames on
`MerchantRule` (a rename with no category would need a nullable category); suggestions for
partial learned matches.

## 2026-10-24: Read-only chat (refines "AI only proposes, the user confirms", "AI data rules wording" and "LLM gateway")
Decision: `apps/ai/chat.py` answers questions with the large `chat` model, read-only tools
(`get_accounts`, `get_spending`, `get_budgets`, `get_income_expenses`, `get_holdings`,
`find_transactions`; strict schemas, none writes) and a cached `FinancialProfile`. Every number the
model sees is a Decimal sum computed in Python by a `prompt_data` builder, and the system prompt
tells it to quote only those; any number in an answer not found in the profile or the tool
results is shown under the answer as "check these in the app" (small whole numbers and years
aside). The profile today holds net worth and accounts by type, this month's income, spending and
top categories, the last three full months' averages and this month's budgets; goals, income
periods and planned expenses join it in Milestones 4 and 5. It's rebuilt when the day changes or
a fingerprint (row counts and newest update over accounts, balances, holdings, transactions,
categories and budgets) does. Holdings reach the AI by security type only, never a name or
ticker, which keeps them inside the approved "totals" wording and away from picks. Investing is
education only: the page always shows the disclaimer, the prompt forbids recommending or
predicting any security, and an answer whose question or text is about investing carries the note
too. A question the scanner flags is blocked by the gateway and stored nowhere; only answered
turns are saved (a failed turn leaves the text in the box); a turn waiting on a rate limit
between requests is kept as a `PendingTurn` (question, messages and tool answers so far, draft
proposals, tokens and rounds, encrypted) until it's answered, fails or is cancelled, and only
then becomes chat messages, so nothing is asked or saved twice; one waits per chat at a time,
held by a lease so two tabs can't run it together. Chats (encrypted) are kept until the
user deletes one (audited); the Milestone 6 export and delete will cover them. A turn runs in its
request: at most 5 model calls, each started only with 65 of its 200 seconds left (a turn that
runs out after some progress carries on at once in a new request, as a `PendingTurn`). The gateway
now carries tool results back (`assistant_message`, `tool_message`) for all three adapters, and
its scanner skips the providers' own tool call IDs: a live Groq run showed those opaque IDs
blocked every second round as "API key". htmx no longer settles `style` attributes (the CSP
refused the copy). The chat is "Ask AI" under Overview in the sidebar; the AI activity page gained
an All/Chat/Suggestions filter instead of a second log.
Why: The roadmap's chat with the AI rules as logged; nothing in the docs set chat retention, and
keeping chats like the rest of the user's data, with delete, is the least surprising default.
Checking numbers after the fact is the only way to hold an LLM's prose to "all math in Python".
Alternatives: purging chats after N days (easy to add as a cron job if you prefer); not storing
chats at all (no follow-up questions); sending security names (closer to picks, not in the
approved list); trusting the prompt alone for numbers.

## 2026-10-25: AI rate limits: pacing and lighter suggestion batches (refines "AI rate limits and caps", "LLM gateway" and "AI suggestions")
Decision: The gateway paces every task against the provider's live limits. Each response
(429s too) is read for `x-ratelimit-{limit,remaining,reset}-{requests,tokens}` (Groq,
Cloudflare: durations like "1m26.4s"), `anthropic-ratelimit-{requests,tokens,input-tokens,
output-tokens}-{limit,remaining,reset}` (RFC 3339) and `retry-after`, and remembered in the
cache per user, provider and model until it resets. Before sending, a call needs one request
and its estimated input plus max_tokens; buckets are treated as refilling evenly until their
reset, so it waits only for what it needs. A wait of up to 20s inside the `TimeBudget` (5s
spare) is slept; a longer one raises `RateLimited` without sending (logged `paced`), carrying the
provider, reset time and the limit that holds it: "Groq's rate limit is used up for this minute.
Try again after 10:32 a.m." The chat is the exception (your call, 2026-10-25: "lower the answer
limit, and remove the 20s limit or make it long, and show the estimated wait and the reason"):
its calls ask Groq for max_tokens 2,000 instead of 4,000 (answers and propose calls used at most
562 output tokens live), and they wait as long as the turn's 200s leave a call's 65s, telling
the page (`on_wait`). A wait that doesn't fit keeps the turn as a `PendingTurn` that the browser
resumes at the reset; only a wait ending more than 15 minutes after the question (a daily or
monthly limit) is still the error. While a turn waits, the chat shows why ("Your Groq plan allows
8,000 tokens a minute, and each AI step is counted against it up front. Waiting for it to
refill.") with a countdown; see "Read-only chat". Groq's names were confirmed on a live response (requests are per day, tokens per minute,
and a call is charged prompt + its whole max_tokens up front: 104 + 300 took 404); the
providers' docs weren't reachable here, so Anthropic's follow its documented scheme and
anything missing or malformed is ignored. Suggestion batches are one `categorize` call that
returns category and, for `rename` ids only, a tidier name (strict `{"rows": [{"id",
"category", "name"}]}`), sent as compact JSON (categories by kind, rows as arrays), reasoning
effort low (Groq's `reasoning_effort` for `openai/gpt-oss-*` only: Cloudflare's endpoint isn't
confirmed to take it and Claude doesn't reason unless asked) and max_tokens 600 + 30 a row
(1,200 for 20). The processor-handle and `wants_name` rules are unchanged. If the user picked a
different model for "Tidier merchant names", names still go to that model in a second call.
Measured live on Groq gpt-oss-20b, 20 rows: before 197 tokens a row used (2 calls; names
reasoning alone 1,224 tokens) and 293 a row charged against the minute limit; after 68-84
used and 103 charged (1 call), and 45 rows took 3 calls at 76 a row in the browser check. The
suggestions page, review and transactions list show the reason with "120 of 340 rows done;
carrying on at 10:32 a.m.", a progress bar (done of done + still queued), and resume by htmx
`load delay:Ns` at the reset (60s after an outage) while the page is open.
Why: Two calls per batch, each repeating the instructions and category list, default reasoning
and max_tokens 2,000 reached ~12.7K tokens a minute against Groq's free 8K, so suggestions
stalled after ~120 rows with a vague message. Reading the live headers adapts to any tier
without hard-coding limits.
Alternatives: fixed per-provider limits in routing (wrong for paid tiers and drifts); a fixed
delay between batches (slow when there's room, still 429s when there isn't); dropping the
separate names model pick (a visible settings change, not needed for the default case);
Groq's json_schema response format (no fewer tokens, and the local strict check stays anyway).
For the chat's waits: handing every wait to the browser (an extra request even for a few
seconds); streaming the wait to the page (a long-lived connection, which Vercel functions don't
suit); keeping the turn in the browser (it would post back tool answers the server must trust).

## 2026-10-25: Income periods, recurring expenses and the monthly plan
Decision: Income periods and recurring expenses are CAD amounts per payment with a frequency
(once, weekly, every 2 weeks, twice a month, monthly, yearly), a first-payment start date and an
optional included end date; labels and merchants are encrypted. A month counts the actual
payment dates in it rather than a monthly average. Twice a month pays on the start day and 15
days from it. Planned spending is recurring expenses plus each top-level budget minus the
recurring expenses in its category or subcategories (never below 0), so rent entered as both a
recurring expense and a budget isn't counted twice. Gross income counts as entered, with a note,
until net pay estimates exist. The plan page shows planned amounts and links to Budgets for
actual spending. Items are deleted or ended with an end date; there's no archive. The Term FK
waits for term mode.
Why: Matches budgets (CAD only, Decimal, Python) and the dated-period model in architecture.md.
Real payment dates show the 3-paycheque months a biweekly job really has. Product calls made
during /build with auto-continue on; change any of them if you'd like it differently.
Alternatives: monthly-equivalent amounts (hides 3-paycheque months); USD income (no need yet);
budgets added on top of recurring (double counts); actual spending on the plan page (Budgets
already shows it).

## 2026-10-25: Net pay estimate: annual tax, standard credits plus tuition, side income as a job
Decision: Gross income periods are taxed per calendar year on the total they pay that year, with
the result spread over that year's payments in proportion (your call: annual tax, not payroll
withholding). Credits are the standard set plus federal tuition from a yearly `TuitionYear`
(T2202 amount, optional carried-forward override from the notice of assessment), claimed up to
nil federal tax with the rest carried forward (your call). Gross side income is taxed like
employment (your call). Tables are hand-written yearly dataclasses in `apps/planning/tax_tables.py`
(2025 with the blended 14.5% lowest rate, and 2026); a year without a table uses the nearest one,
with a note. No Ontario tuition credit (eliminated for tuition after 2017). Net income periods
aren't added to taxable income. The net pay page also has a "try an amount" form (no tuition).
Why: True after-tax savings for a co-op student, who is over-withheld and refunded. Values were
checked against KPMG, EY and TaxTips summaries of CRA's T4127, because canada.ca is blocked from
the cloud container. Tests pin hand-worked examples to the cent.
Alternatives: payroll (T4127) withholding per payment (matches deposits but understates co-op
savings); a third-party tax package (another dependency to keep current, for formulas this small); including net income in taxable
income (net amounts are already after tax, so the gross-up would be a guess).

## 2026-10-25: AI proposals (refines "AI only proposes, the user confirms" and "Read-only chat")
Decision: The chat gets three propose tools now: `add_income_period`, `add_recurring_expense` and
`set_category_budget` (creates a budget or changes its amount, period and start). None deletes,
ends or archives anything, and none touches accounts or transactions. Money is sent as text
("795.00"; a leading $ and thousands commas are dropped) and parsed to Decimal, never a JSON
number. Categories are named by the user's own expense category names; an unknown one goes back
to the model with the list. A proposal is a pending `AIProposal` (encrypted values, summary and
Python preview) shown under the chat answer and on `/ai/proposals/`, re-checked against today's
data whenever shown, and expires after 7 days. Confirm applies it through the app services in
one transaction as actor AI with `AuditEvent.proposal` set, and the confirm itself is an audited
user update; reject and tweak (the app's own form, the budget's category fixed) are audited user
updates, and a tweaked proposal is marked and still needs Confirm. Statuses are pending,
confirmed, rejected and expired: a confirm that fails validation leaves the proposal pending with
the reason, so there's no "failed" state. The chat page now says the AI can propose changes.
Previous chats stay hidden while AI is off (as before); `/ai/proposals/` still works then.
Why: The framework the next task (natural-language bundles with the savings effect) builds on;
the three tools are the ones architecture.md named. Product calls made during /build with
auto-continue on; change any of them if you'd like it differently.
Alternatives: proposals only from a separate "propose" page (no way to try them before the next
task); JSON numbers for money (floats); a "failed" status (a dead end the user can't tweak out
of); no expiry (stale previews confirmed weeks later).

## 2026-10-25: Natural-language bundles and tightening this week (refines "AI proposals")
Decision: The proposals from one chat answer form a `ProposalBundle`, decided together:
Confirm all applies every pending one in one transaction (all or none), Reject all rejects
them, and each item keeps Tweak and, while others wait, Leave out. The bundle's preview is the
effect on projected monthly savings, computed by the monthly plan with the unsaved changes
swapped in (`planning.plan.compare`, so gross pay is taxed with the rest of its year): the
average left over a month now and with the changes over 12 months from this month (or from the
first change if it starts later), the change a month and over the 12 months, and each month
that changes. It's stored on the bundle when saved and when confirmed, and recomputed from
today's data while anything waits (a proposal that can't be applied is left out of it and
blocks Confirm all). The model gets the bundle's effect after each propose call, to quote.
In a chat turn, an income or expense draft already over before today is refused with the same
dates a year on; the prompt says a month without a year is its next one and to propose rather
than ask when the tools' date rules fill a gap (only months given: the 1st of the first to the
last day of the last; a cost with no dates that goes with another change uses its dates). One
budget per category per bundle. "Tighten my budget this week" is a read tool,
`get_week_tightening` (`budgets/tighten.py`): per top-level expense category, a cap for the
week from the usual week (average of the 8 full weeks before) or its budget for the week when
lower, less 20%, rounded down to $5, never below what's spent, with what's left per day and
what it saves; categories holding an active recurring expense are fixed costs and left out.
A cap the user wants kept is proposed as a weekly budget. Prompt and tool text were kept short
(no separate monthly-plan tool) because every chat call on Groq's free tier waits for its
tokens.
Why: The roadmap's bundle preview, with all money math in Python and the net pay estimator
behind the savings figure. Product calls made during /build with auto-continue on (20% trim,
$5 rounding, 8-week usual, fixed costs out, Leave out per item); change any if you'd like.
Alternatives: one preview per proposal (no combined effect); confirm one by one only (the
co-op and its rent half-applied); the AI choosing caps (math outside Python); a stored
"suggested budget" page (the chat already explains the caps).

## 2026-10-25: AI eval details (refines "AI eval harness" and "Enforcing no global keys")
Decision: `apps/ai/evals/cases.json` holds 10 chat messages on a fixed today (2026-10-25):
eight that should propose (co-op plus rent written out and in shorthand, the case where live
runs asked for dates or a label; net biweekly part-time pay; a phone plan; one-off tuition; a
one-off gross bonus; a weekly budget; two budgets at once) and two that should propose nothing
(a job with no pay given, and a cancel/delete request). Each expected call is one right answer
plus rules (label words, accepted lists or date ranges, ignored and must-be-empty fields); a
case passes only when every expected proposal is made with every field right and nothing
else is proposed. Each case runs as a new chat's first turn through `chat.dry_run`: the real
prompt, profile, tools and checks, saving nothing, with rate-limit waits slept through as the
page's resume would. The command picks the model with a DEBUG-only
`gateway.model_override(provider, model)` (the user's own key for that provider, never
another) instead of changing the user's saved model picks, takes `--email` (like
`check_ai_models`), and accepts any model ID the provider's live list offers that key, so
candidates not yet in `routing.py` can be compared. The offline check (normal test run)
validates every expected answer and accepted alternative against the tool schema and
`proposals.draft`.
Why: Faithful to what users get (same code path and limits) while leaving no chats or
proposals behind; the override keeps the eval inside the gateway with no global-key path;
fixed dates keep the expected answers stable. Choices made during /build with auto-continue
on (which cases, strict kinds such as one_off for a bonus); change any if you'd like.
Alternatives: temporarily editing the user's `task_models` (only offered models, and a crash
would leave it changed); multi-turn cases (harder to score; later if needed); scoring with an
LLM judge (not deterministic, and math or judgment outside Python).

## 2026-10-25: Runway: cash less credit cards, trailing average, planned income on top
Decision: Liquid savings are the cash accounts (chequing, savings, other) counted in net worth,
valued today, less credit card balances owed. TFSA and non-registered investments give a second
"counting investments" figure; FHSA and RRSP never count; lines of credit and loans aren't
subtracted (their payments are in spending). Current spending is the average net spending
(budgets' and charts' rules) over the last 3 full months by default (6 or 12 on the page and in
the chat tool), counting only months the transactions cover (they start by the 7th and reach
the last 7 days). The projection adds planned income periods (gross after the net pay
estimate, via the Planner's NetPay) month by month from tomorrow; recurring expenses and
budgets are not added, since the trailing average already holds what's paid now. Savings fall
evenly within a month, giving a run-out day and months to one decimal; past 60 months it
"lasts". Three figures: with planned income (the headline), with no income, and counting
investments. Nothing is stored. A Runway item joins the Planning sidebar group, and the
sidebar now marks only the longest-matching item. The chat gets a read-only `get_runway`.
Why: Matches "at current spending your savings last X months" with the roadmap's liquid
assets, trailing spend and income periods. Product calls made during /build with auto-continue
on (what counts as liquid, 3 months, no recurring expenses on top); change any if you'd like.
Alternatives: planned spending from the monthly plan (double counts or misses unplanned
spending); counting all investments or registered accounts as liquid (taxed or restricted);
averaging partial months (understates spending, so overstates runway).

## 2026-10-26: Term mode: a layer over the plan, templates, savings from the runway
Decision: Term mode is a per-user setting (`users.UserSettings.term_mode`, off by default, on a
new Settings page in the account menu). A `Term` (co-op or school, encrypted name, first and last
day) is a layer over the plan: income periods and recurring expenses get a nullable `term` link,
but a term's figures count every item paid in its dates, linked or not, exactly as the monthly
plan would (budgets prorated by days, gross pay after the net pay estimate), so linking never
changes a number and turning term mode off (which only hides the Terms menu item, the forms'
term field and the chat's `get_terms` tool) changes nothing and needs no migration. Templates:
a co-op term can add its pay (kind co-op, gross, every 2 weeks by default, first payday on the
first day) and rent; a school term can add part-time pay (side income, net), monthly rent and
tuition once on its first day; rent and tuition go in the user's Rent and Education categories
when they exist, and every item is linked and editable afterwards. A school term's savings at
its start are the runway's with-income projection for the day before it (current spending
average plus planned income), then the term's own plan moves them, giving the balance at the
end or the run-out day, and a weekly allowance: (savings at start + term income − recurring
expenses) × 7 / days, to finish the term at $0, shown beside what the budgets plan per week.
A term under way counts from tomorrow; a past term shows its planned figures only. Deleting a
term keeps its items, unlinked; editing a term's dates doesn't move its items. The co-op that
ended last before a school term is shown with what it plans to leave over.
Why: The roadmap's toggle, templates layered on income periods, school-term plan and runway
from co-op savings, without a second set of numbers next to the plan's. The runway already
projects savings with planned income, so a term uses its figure rather than a new model.
Product calls made during /build with auto-continue on (templates' defaults and fields, counting
unlinked items, the allowance formula, items not moving with the term's dates); change any if
you'd like.
Alternatives: counting only linked items (a forgotten link would hide rent from the term);
terms that own their items and move or delete them (a migration-free off switch is simpler with
a plain link); savings at the start from the plan's left over instead of the runway (the plan's
budgets aren't what's spent now); a per-term savings target (not asked for yet).

## 2026-10-26: Rollover and safe to spend (refines "Budget details")
Decision: `Budget.rollover_mode` none (default) | carry_forward | to_savings. carry_forward
carries both ways: leftover adds to the next period, overspend comes off it ($40 over a $300
month leaves $260); what a period can spend never goes below $0 and the rest of a deficit keeps
carrying; no cap. to_savings moves nothing: each closed period's leftover (never below $0) is
tallied as set aside, per budget and in total, on the budgets page as a reminder to transfer it
yourself; overspending is absorbed. Rollover counts from the period in which the mode was turned
on (`rollover_since`, no backdating); changing the mode or the period length starts a new run
and resets the carry (a new length drops the old run's entries that overlap the new run).
The daily cron (`settle_rollovers`) saves a `RolloverEntry` per closed period. A transaction
added, edited (date, amount, currency, kind or category), deleted or undone in a settled period,
from any path, marks the budget through model signals (`Budget.resettle_from`); that period and
every later one are worked out again from the data, in memory for the pages at once and saved by
the next cron run. A category moving under another parent re-settles everything; a period with
USD rows lacking a rate re-settles until they have one. A settled period keeps the amount it was
first settled with (`budgeted`), so editing an amount changes the views of past periods (as
"Budget details" says) but not carry already earned; a net refund counts as $0 spent.
Safe to spend today: per budget active today, (its current period's amount + carry − spent) ÷
days left in its own period, today included, never below $0, rounded down to the cent; the
headline adds them up, counting a subcategory's budget only when its parent has none (as the
budget totals do). Shown on the budgets page and the dashboard.
Why: Your answers on overspend, to_savings, the safe-to-spend formula and late transactions;
the defaults (mode none, no backdating, no cap, a mode change resets the carry) were given with
them. Signals catch every write path (imports, Plaid sync, manual edits, merges, category
deletes) without touching each service; marking is one UPDATE, and the work stays inside a
request or the cron, idempotent and resumable. Keeping the settled amount stops an amount edit
from rewriting carry already earned.
Alternatives: re-settling right after each write (an import would re-settle once per row);
recomputing every period on every page view with no stored entries (daily budgets grow without
bound); re-settling with the budget's current amount; a negative carry in to_savings mode.

## 2026-10-26: Sinking funds (refines "Rollover and safe to spend")
Decision: `SinkingFund` in apps/budgets (encrypted name, CAD target, start and target dates,
frequency once|monthly|quarterly|half_yearly|yearly, optional linked account, starting amount,
archived) and `FundAdjustment` ("Add to fund" / "Take out", audited). Your answers: saved so
far is the linked account's balance in CAD as net worth values it, else the starting amount plus
adjustments; required per month and per week = (target − saved) ÷ periods left until the target
date, the current one included, rounded up to the cent; progress is saved ÷ target with
on-track/behind against an even path from the fund's (cycle's) start date; each active fund's
monthly amount is a "Sinking funds" line in the monthly plan that reduces left over, and safe to
spend today's headline takes off the contributions still needed this month spread over the
days left in it (never below $0); runway is unchanged; repeating funds are in scope; no link to
rollover's set-aside tally; a read-only `get_sinking_funds` chat tool, no proposal tool. Where this
differs from the planned design (architecture.md had `SinkingFund` with a stored "saved so
far"): saved so far is now computed from the account or the adjustments, never stored; funds can
repeat; and they feed safe to spend as well as the plan. (The earlier recommendation itself
wasn't written into the docs, so it isn't compared line by line here.)
My calls: (1) Several funds on one account split its balance by target date: the fund needed
soonest takes up to its target, then the next, and the last takes whatever is left (excess
included), so no dollar counts twice; each fund's page says when it shares. (2) "Saved" in
the formula is what the fund held when the current month (week) began, or at the fund's or
cycle's start if later, so the amount stays put all month; "still needed this month" is that
amount less what was added since (between $0 and what's left). The plan counts that amount
this month, and later months what's left after it spread evenly to the target month. (3)
Frequencies every month, 3 months, 6 months, year; the date moves on by that many months on
the original day. (4) A repeating fund's new cycle starts the day after its target date; with no
linked account the target is taken from what's saved then: a surplus carries into the next
cycle, a shortfall doesn't (it starts at $0). A linked account already shows what was spent.
Later cycles plan at target ÷ months per cycle. (5) A one-off fund shows Reached once saved
meets the target and Due from its target date; past the date it stops counting in the plan and
safe to spend until you move the date (edit) or archive it. (6) Adjustments only on funds with
no linked account, dated today or earlier and not before the fund's start, and a take-out can't
exceed what the fund holds; linking an account keeps the tally for if it's unlinked. (7) No
linked balance yet (or a USD one with no rate) counts $0, with a note; an overdrawn account
counts $0; debt accounts can't be linked. (8) The funds' per-day amount rounds up (the budgets'
rounds down), so the headline errs low. (9) The chat tool sends no names: funds are told apart
by target and date.
Why: Splitting by date funds the nearest cost first without asking for an allocation per fund;
a month-start basis stops the required amount drifting as you save and makes "still needed this
month" exact. Not carrying a shortfall avoids a fund that starts every cycle in debt.
Alternatives: a warning only on shared accounts (still double-counts); an amount allocated per
fund (more input); recomputing per month from today's saved (double-counts this month's saving);
carrying shortfalls as negative saved.

## 2026-10-26: Recurring expense detection and the subscription audit (refines "Income periods, recurring expenses and the monthly plan")
Decision: Your answers: detection only suggests: the Recurring & subscriptions page
(/planning/recurring/, Planning in the sidebar) lists detected candidates with Confirm and
Dismiss; Confirm makes a `RecurringExpense` with source detected that counts in the plan,
Dismiss is remembered per merchant (`RecurringDismissal`, migration planning 0004), and nothing
enters the plan until confirmed. Rules: expense transactions only (never transfers), 13 months
back, grouped by `Transaction.merchant_key` across all accounts; spacing weekly (7±2 days), every
2 weeks (14±3), monthly (28-33), every 3 months (85-97) or yearly (355-375); at least 3 charges
(2 yearly); each within ±10% or $2 of the median; the amount is the latest charge in CAD (USD at
the transaction-date rate); a last charge more than 1.5 intervals ago isn't offered; merchants an
existing recurring expense covers are left out. A candidate is pre-flagged as a subscription when
its charges are in Subscriptions or a subcategory; the user can untick it when confirming or
edit it later. The headline "N subscriptions totaling $X/mo" counts recurring expenses marked as
subscriptions and active today as a monthly equivalent (weekly ×52/12, every 2 weeks ×26/12,
twice a month ×2, every 3 months ÷3, yearly ÷12) with the yearly total beside it, plus "N more
detected, not yet confirmed"; the monthly equivalent is display only and the plan keeps real
payment dates. Per item: last charge, next expected date, a price change ("was $16.99, now
$18.99") and "No charge lately" on subscriptions with no charge in 1.5 intervals; a headline
card on the dashboard. Detection runs per page view; only dismissals are stored. A read-only
`get_subscriptions` chat tool. A confirmed item starts on the latest charge with no end date,
takes the charges' most common category, and its label and merchant are the cleaned merchant
name (encrypted as usual). Full price-increase alerts stay in Milestone 7.
My calls: (1) Every 3 months is a new `Frequency.QUARTERLY` ("Every 3 months", paid on the start
day every third month), shared by income periods and recurring expenses and offered to the AI's
propose tools too, rather than mapping quarterly charges to monthly (wrong amounts) or yearly.
(2) "Regular spacing" means the latest run: walking back from the newest charge while each gap
fits one cadence, so a price change or an old one-off charge doesn't hide a subscription; the
amount rule then applies to that run. Several subscriptions billed under one merchant on the same
day (Apple) break the spacing and aren't detected. (3) A recurring expense covers a merchant when
its merchant or its label has the same key and it hasn't ended; an ended one doesn't, so a
resumed subscription can be offered again. (4) Price changes compare the two latest charges in
their own currency, so a USD price doesn't "change" with the exchange rate. (5) "N more detected"
counts only candidates pre-flagged as subscriptions; the page lists every candidate. (6) "No
charge lately" counts from the later of the last matching charge and the item's start date, so a
just-added subscription isn't flagged; one with no matching charge at all is flagged once 1.5
intervals pass its start. (7) The page and the chat list items active today only (one-offs
aside); the full list stays on Income and recurring expenses. (8) Dismissed merchants are listed
on the page with "Offer again" (a GET confirm page, then delete). (9) The chat tool sends a
merchant name only from a matching charge, the way `prompt_data.transaction` sends it (only the
processor's name for PayPal, Venmo and the like); a recurring expense's own label and merchant
are typed text, so a subscription with no matching charge goes out with `merchant: null`. (10) A
USD charge with no exchange rate is left out of detection and counted in a note.
Why: Detection stays a suggestion (the AI and the app only propose, the user confirms); storing
only dismissals keeps one source of truth for the plan. Real payment dates stay in the plan, so a
monthly figure can't distort 3-paycheque or quarterly months.
Alternatives: storing detected candidates (stale as transactions change); mapping quarterly to
monthly (overstates a month) or yearly; counting every candidate in "N more" (mixes rent-like
costs into a subscriptions headline); sending typed labels to the chat (the data rules send
merchants only as cleaned from transactions).

## 2026-10-26: Contribution room tracker (refines "Investments depth", "Balances and investments" and "Currency: CAD budgets, USD accounts converted")
Decision: Your answers: (1) a new `Transaction.registered_flow` (contribution | withdrawal |
none), set automatically for rows in TFSA, FHSA and RRSP accounts (money in a contribution,
money out a withdrawal, except income-category rows and transfers linked to another of the
user's accounts of the same type) and editable per transaction; Plaid's investment rows keep
`is_contribution`, and their cash withdrawals count as withdrawals; no manual "add contribution"
entry. (2) One `ContributionRoom` per type per year (TFSA room on January 1, FHSA participation
room, RRSP deduction limit less unused contributions) with an optional note. (3) Estimates for
years not entered, labelled "estimate", an entered figure always wins: TFSA unused room + last
year's withdrawals + the yearly limit (`planning/contribution_limits.py`, $7,000 for 2025 and
2026); FHSA $8,000 + unused carryforward (at most $8,000), never past $40,000 in all, from the
year the first FHSA opened (a setting) with optional contributions before tracking; RRSP no
estimate, last year's unused room shown as a minimum, asking for the NOA figure. (4) RRSP
contributions from day 61 of a year to day 60 of the next count toward that year. (5) TFSA and
FHSA warn on any excess, RRSP past $2,000 with a softer notice up to $2,000, a near-limit notice
under $500 left; shown on the Contribution room page (/planning/contributions/, Planning), a
dashboard card only with a warning, and a note on the registered account's page. (6) Accounts of
a type are pooled; moves between own same-type accounts are neither. (7) The Bank of Canada rate
on the contribution date; a USD row with no rate is left out with a note. (8) A read-only
`get_contribution_room` chat tool, no proposal tool.
My calls: (1) The flow is derived in `Transaction.save()` like `merchant_key` (so imports, Plaid
sync, edits, transfer links and category moves all keep it current without touching each
service), with `registered_flow_set_by_user` marking the user's pick; the pick is audited, the
derived value isn't. A changed account type re-derives the user's rows
(`refresh_registered_flows`); leaving a registered type drops the pick. The flow page offers
"Work it out automatically" to hand it back. (2) `ContributionRoom` lives in `apps/planning`
(next to `TuitionYear` and the tax tables, and the page is under Planning), not in banking as
first sketched. (3) An account with Plaid investment activity counts that from its first row
on and its transactions only before it, so a movement read both ways never counts twice. (4) A
TFSA estimate needs one entered year to start from (the app doesn't know when the user turned
18); the TFSA limits table goes back to 2009 and a later year uses the latest limit, saying
so. (5) The FHSA excess carries as negative unused room (CRA's excess persists until new room
absorbs it); contributions before tracking count in the year before the first tracked FHSA
year (or the opening year), the cautious choice for carryforward. (6) Warnings are for this
year's room (the RRSP's current NOA period); past years show in the "Every year" table. A
passed RRSP minimum gives a notice asking for the NOA figure, not a penalty warning. (7) FHSA
details (opening year, earlier contributions) are `UserSettings` fields edited at
/settings/fhsa/, linked from Settings and the room page. (8) The chat tool takes an optional
`year` and sends per type: left first, then room and its basis in words, contributed, the
warning text, TFSA withdrawals, the RRSP period and FHSA lifetime totals; never account names
or the note. (9) Plaid-reported contributions on the account page are relabelled as Plaid's,
beside the pooled room note.
Why: Your approval of the recommendations. Deriving the flow on save keeps one rule in one
place; pooling and the CRA-figure-wins rule match how CRA tracks room per person.
Alternatives: a manual contribution log (double entry); computing flows on the fly with only an
override stored (no stored flag to show in lists); estimating TFSA room from a birth year
(asks for more personal data); counting both Plaid investment rows and transactions (double
counts).

## 2026-10-26: Goal planning: goals are sinking funds of kind goal (refines "Sinking funds"; replaces the planned `Goal` model in architecture.md)
Decision: Your answers: a savings goal is a `SinkingFund` row with a new `kind` (fund | goal,
default fund, migration budgets 0004), so goals reuse the funds' maths, the split of a shared
account (a dollar counts once across funds and goals), Add/Take out and the detail page. Goals
are savings only (no debt payoff or net worth targets), linked like funds (one non-debt account
or a manual tally, never several accounts), one-off only (no Repeats; Reached once saved meets
the target, Due from the date). Goals have their own page at /planning/goals/ under Planning;
the Sinking funds page lists funds only. Goals count like funds: a "Goals" line (and cash-flow
column) in the monthly plan that reduces left over, and this month's still-needed amount off
safe to spend today (one combined per-day figure, worded "sinking funds and goals"); runway is
unchanged. The chat's `get_sinking_funds` became `get_goals_and_funds` (no names; items told
apart by kind, target and date). Two propose tools: `add_goal` (name, target as text money,
target date, optional start date and amount already saved; no account, linked via Tweak) and
`update_goal` (new target amount and/or date); both join bundles, with previews of required
per month and week and the savings effect through `plan.compare`. No archive or delete tools,
nothing for sinking funds. This replaces architecture.md's planned separate `Goal` model
("name, target amount and date, linked fund or accounts").
My calls: (1) `update_goal` names a goal by an opaque `goal_ref` that `get_goals_and_funds`
returns: "goal-" plus 8 letters (no digits, so the scanner never mistakes it for a number)
from a keyed hash (`crypto.blind_index`, purpose `ai.goal_ref`) of the goal's id. It's stable
across turns, reveals nothing, and `find_goal` accepts it only for the user's own active goal
(another user's, an archived goal or a fund's ref is "no goal with that goal_ref"); the
proposal stores the goal by id and is re-checked when shown and confirmed. (2) The model never
sees a goal's name: the user's summary names it, the model gets a separate summary with the
ref (`Kind.model_summary`), and previews carry no names (a linked account shows as "your
linked account's balance"). (3) `add_goal`'s name is checked with `scanner.scan_text` and
refused with the finding's kind (the model's validator also refuses account numbers). (4) In a
chat turn a target date already past is refused with its next date, and a goal is changed at
most once per bundle. (5) `add_goal`'s argument is `starting_amount` (what the user already
saved, $0 allowed), so eval scoring compares it directly; the AI eval gained an 11th case,
"I want to save $10k for a car by August" (a goal's `name` scored by `label_words`). No
`update_goal` eval case: it needs a seeded goal, which the eval's new-chat cases don't have.
(6) The fund views serve both kinds (`kind` on the view; a row of the other kind is a 404) and
the URLs come from one `fund_patterns(prefix, kind)`.
Why: One engine means no second set of numbers and no double counting between funds and goals;
an opaque keyed ref lets the AI pick a goal it can't name without exposing ids or names.
Alternatives: a separate `Goal` model (duplicate maths and a second shared-account split);
positional refs like "G1" (shift when a goal is added mid-chat); the goal's UUID (an internal
id in prompts); matching goals by target and date (ambiguous when two match).

## 2026-10-28: Scenario simulator (refines "Runway: cash less credit cards, trailing average, planned income on top" and "Natural-language bundles")
Decision: Built to your answers (four kinds of lever, both baselines side by side, a read-only
chat tool linking to the page with the inputs in the query string, nothing stored, 3/6/12
months defaulting to 6). My calls: the window is the next full calendar months from the 1st of
next month (both baselines line up on whole months; a one-off must fall inside it). Category
levers are for top-level expense categories, one lever per category, at most 8 levers. A
category lever replaces that category's 3-month average against recent spending, and becomes an
edited or new budget against the plan; cutting an unbudgeted category leaves the plan as it is,
with a note. "Change income" ends the saved period the day before and adds unsaved pieces for the
new amount and for what resumes after "until", keeping the old paydays; "all income" can only be
stopped (a gap). The chat tool is `get_scenario`, not `run_scenario`: the existing guard test
requires read tools to start with get_/find_. The chat can't see recurring expense or income
labels, so it cancels a subscription by get_subscriptions' merchant and models a raise as extra
income and a gap as pause_income (all income); cancelling any expense or changing one income
period is on the page. The link lives in `ChatMessage.tools_used` as `{"label", "url"}` (no
migration); it holds only ids, numbers, enums and dates, no free text, and never goes to the model.
`plan.compare` gained `start=` to fix the window. One prompt line: a live run asked for a habit's
cost instead of letting it default.
Why: Matches "Scenarios are computed on the fly, not stored" and the AI data rules (no labels or
ids to the LLM); one parser (the page's form) checks both the page and the chat.
Alternatives: starting this month (a partial month against whole-month baselines); a new
`links` field on ChatMessage (a migration); letting the model write the link (the chat filter
never renders model links); opaque refs for every recurring expense and income period (a new
read tool, more tokens on every call).

## 2026-10-28: Remaining graphs on a Trends page (refines "Charts dashboard details")
Decision: Built to your answers: a new Trends page under Overview with the month pager holds month
over month, week over week, savings rate, top merchants, a spending calendar with no-spend and
dining-out stats and the month-end projection; the dashboard only gets a projection card linking
to it. The projection is spent so far + recurring expenses still due + the 3-month everyday pace
(recurring charges left out) for the days left, against the monthly plan's spending. Dining is the
category named "Dining" and its subcategories; a no-spend day has no money out on an expense row.
My calls: the calendar is a server-rendered HTML table, not a Chart.js chart; its shades rank each
spending day among the month's (quarters), because shading by the biggest day left every day but
rent's in the palest shade. A planned payment counts as paid when a charge from its merchant or
label posted in the 7 days before its date. Month over month and top merchants use horizontal
bars (category and merchant names stay readable on a phone). The savings rate's overall figure
counts only months with income.
Why: Your approval of the plan. An HTML calendar needs no new vendored plugin, works without JS
and is readable by screen readers; rank shading keeps the calendar useful whatever one big day is.
Alternatives: a Chart.js matrix plugin; shading by share of the biggest day; a dining-categories
setting (a migration) instead of matching the name.

## 2026-10-28: Proactive insights and weekly check-ins (refines "Daily cron endpoint", "AI data rules wording" and "Read-only chat")
Decision: Built to your answers. (1) Eight rule-based card kinds computed in Python, thresholds
as code constants, no settings: a budget over or on pace to go over this period; a category up
≥25% and ≥$50 on last month; the month-end projection over the plan; a newly detected recurring
charge or a price increase; a goal or sinking fund behind; a contribution room over (or RRSP
notice) warning; good news (3+ no-spend days in a row, or the savings rate up on the month
before); a Plaid connection to reconnect. (2) Cards are computed on every page load; only a
dismissal is stored (`InsightCard`: kind, period key, dismissed_at), so a dismissed card stays
gone for its period. (3) Up to 3 cards at the top of the dashboard by severity with "See all";
a new Insights page under Overview lists every card and the check-in history; the latest unread
check-in is a dismissible card on the dashboard until it's opened. (4) The first daily cron run
on or after Monday (America/Toronto, Monday weeks, fixed constants) writes the check-in for the
week just ended, tracked by `UserSettings.last_checkin_date`; skipped with no transactions that
week; a missed run catches up only the latest week. (5) Every `CheckIn` is kept with its numbers
JSON and its text, encrypted, until the user deletes it; the Insights page lists them newest
first. (6) A check-in covers spending against the 12-week average, the top 3 categories with
their change, budgets over/under (one an earlier overspend used up, with nothing spent since, is in
neither and said on its own; a net refund counts as nothing spent), no-spend days, goal savings, this month's projection and the
week's cards. With AI on, the large model gets only those category-level figures as strings
(`prompt_data.checkin`, `summaries` task): no merchant, account, goal or institution names or
identifiers; in the leak test; scanner applies; every number checked with the unverified-numbers
check; on any failure, rate limit, block or unverified number the template text is kept
(written_by template) and the cron never retries in the same run. (7) No opt-out: check-ins are
on for everyone, AI prose follows the AI toggle.
My calls: a week with no transactions is marked handled too (a late import doesn't bring it
back); the "change" for a category is against its own 12-week average, and the average counts
only weeks from the first transaction's week on (a new user's average isn't diluted by empty
weeks); "goal savings" is the change in saved amounts across the week (`Book.saved_at_start`
at both ends); the category-up rule compares this month so far with all of last month, so it
only fires once a category has clearly passed it; a recurring charge is "new" for 31 days after
it became regular; good news for the savings rate compares the last full month with the one
before. The check-in's numbers are encrypted as well as its text (they hold the cards' texts,
which name merchants and goals). Card period keys use a keyed hash for category and merchant
names. The gateway call passes `max_wait=0`, so neither pacing nor a 429 is waited out or
retried; the answer is also run through the scanner and capped at 4,000 characters. A check-in
can be deleted (audited), and a deleted week isn't written again. Two migration files, not one:
Django migrations are per app (`insights/0001_insights`, `users/0005_last_checkin_date`).
Why: Your approval of the recommended set. Computing cards on load keeps them in step with the
data without a worker; storing only dismissals is the smallest state that makes Dismiss stick.
Alternatives: storing cards from the cron (stale between runs); an opt-out setting (a
migration and a settings row for something you chose to keep on); waiting out a rate limit in
the cron (holds the daily run for other users).

## 2026-10-28: Monthly summaries (refines "Proactive insights and weekly check-ins")
Decision: Built to your answers. (1) A summary covers the calendar month just ended: what changed
(spending against last month and the 3-month average, income and savings rate against last
month, net worth at the month's end, the 3 categories that rose and the 3 that fell most), what
went well (budgets kept, categories down, no-spend days, money into goals and funds, targets
reached) and what to watch (budgets over, categories up past the insight card's 25%/$50 rule,
new recurring charges and price increases, goals behind, contribution room warnings, next
month's bills and planned spending). (2) Written by the daily cron from the 1st (America/Toronto)
and backfilled: a user's first run writes every month from the first transaction's month, at
most 12 months back. (3) Stored as `CheckIn` kind monthly, listed in its own "Monthly summaries"
section on the Insights page; the dashboard notice shows an unread summary before an unread
check-in. Numbers from Python, prose by the AI when on (`summaries` task), the template
otherwise.
My calls: `UserSettings.last_summary_date` moves on after each month (oldest first, each in its
own transaction), so a run cut short by its 90s share carries on the next day and missed runs
are caught up the same way (still within the 12 months); a month with no transactions is
marked handled, and a deleted summary isn't written again. A user with no transactions isn't
marked, so a later import gets its backfill. Past months are summarized as at their end
(goals, recurring charges, room), so a backfilled month doesn't report today's state; "next
month's bills" appears only on the latest month. The AI gets the numbers without goal, fund,
recurring expense or merchant names (`prompt_data.monthly_summary`, in the leak tests); after
one fallback in a run (rate limit, error, scanner hit, unverified number), the rest of that
run's months use the template, so a backfill doesn't burn the free tier. The check-ins' AI
call became `checkins.write_prose`, shared by both. One migration (`users/0006`).
Why: Your approval of the recommended contents and history, and backfill so a new user sees a
history right away. Reusing CheckIn keeps one set of pages, audit and encryption.
Alternatives: catching up only the latest month (no history for new users); a separate
Summary model (duplicate pages); AI prose for every backfilled month regardless of failures.

## 2026-10-28: Production deploys from a `production` branch (resolves the note on "Every finished task merges into main")
Decision: Vercel's production branch is `production`, and vercel.json's `git.deploymentEnabled`
turns off deployments for every other branch (`"**": false, "production": true`). Tasks keep
merging into main through merge-task; only /ship deploys, by fast-forwarding `production` to
main (`git push origin main:production`, after asking you).
Why: Your answer. Merging a task no longer deploys without /ship's review, and turning off
preview deployments keeps unreviewed branches from running against the production database
with production secrets.
Alternatives: deploying from main on every merge; stopping auto-merge; preview deployments on a
separate Neon branch (more setup, no current need).

## 2026-10-28: Vercel zero-config Django, build-step migrations, Brevo SMTP
Decision: Vercel's zero-config Django support: it finds `manage.py`, serves `WSGI_APPLICATION`
(`config.wsgi.application`) and runs collectstatic itself. The only build hook is
`[tool.vercel.scripts] build = "python scripts/vercel_build.py"`, which on production builds runs
`migrate --noinput` and `createcachetable` with `DATABASE_URL` set to `DIRECT_DATABASE_URL` and
fails the build on any error. The function gets Hobby's 300s and excludes tests, docs, scripts
and .claude from its bundle. Region iad1, with Neon in AWS us-east-1. Cron `0 10 * * *` UTC.
Production adds `sslmode=require` (a stricter URL value wins) and the DatabaseCache. Email is
Brevo's free SMTP relay from one verified sender. X-Real-IP is confirmed from Vercel's
request-headers docs: Vercel overwrites X-Forwarded-For with the client address and X-Real-IP
is identical to it, so the lockout key can't be spoofed.
Why: Vercel's current Django docs (July 2026) make the old `builds` + `build_files.sh` pattern
unnecessary. Migrating in the build keeps migrations off request time, and a failed migration
leaves the previous deployment serving. Neon's pooler can't run migrations reliably. iad1 is
Vercel's default region and Neon has it next door. 10:00 UTC lands around 6am Eastern, so the
weekly check-in and monthly summary are ready by morning. Brevo was your choice: free with no
domain to verify.
Alternatives: a `buildCommand` in vercel.json (overrides the pyproject hook, same effect);
running migrations from your machine (easy to forget); Resend (needs a domain); Gmail (your
personal address).

## 2026-10-30: Runtime dependencies are declared in pyproject.toml as well as requirements.txt
Decision: `pyproject.toml` has a `[project]` table (no build-system) whose `dependencies` mirror
`requirements.txt`; a test fails if they differ. `requirements.txt` stays for `setup_venv.sh`.
Why: the first Vercel build failed with `No module named 'django'`. With a pyproject.toml present
Vercel installs from it, not from requirements.txt, and ours listed nothing, so the build hook ran
in an empty venv. The earlier deploy decision assumed requirements.txt was installed.
Alternatives: a build script that pip-installs requirements.txt (fixes the hook but leaves the
function bundle empty); dropping the `[tool.vercel.scripts]` hook and pyproject (loses build-step
migrations); generating the list from one file at build time (more moving parts).

## 2026-10-30: A deployment's own Vercel URL is allowed
Decision: `production.py` adds Vercel's `VERCEL_URL` (this deployment's hostname) to
`ALLOWED_HOSTS` and `https://<it>` to `CSRF_TRUSTED_ORIGINS`. `DJANGO_ALLOWED_HOSTS` and
`APP_BASE_URL` stay the stable domain (copiamoney.vercel.app); invite and email links still use it.
Why: per-deployment URLs returned 400, and Vercel's cron may call the deployment's hostname.
Alternatives: `.vercel.app` in `DJANGO_ALLOWED_HOSTS` (accepts any Vercel hostname); leaving it
(deployment URLs stay unusable).

## 2026-10-30: Invites from the admin, and branded account emails
Decision: superusers create invites in the admin (an "Add invite" page that shows the link once);
the list stays read-only and `create_invite` stays. Account emails get HTML layouts with a
plain-text part, branded with `APP_NAME` ("Copia") and `APP_BASE_URL`, with no subject prefix.
Why: Vercel has no shell, so every invite meant a local setup with production variables; allauth's
default emails were plain text saying "Hello from <host>". Adding an invite needs a superuser, so
the first account is promoted once in the database.
Alternatives: an invite page for every user (a product decision, not made); a build-step or
variable bootstrap (puts an invite link in build logs); an email service's templates (a second
place to keep copy, not in the repo).

## 2026-10-31: Holdings without Plaid (refines "Balances and investments")
Decision: when Plaid can't provide holdings for an item (CIBC: its institution products have no
`investments`, so `/investments/holdings/get` answers `PRODUCTS_NOT_SUPPORTED`), the app records
that status and says so on the account page. Users may enter holdings by hand for such accounts:
free-text name and ticker, one snapshot per account per day that a later save replaces, shown with
its "as of" date and the difference from the account balance. Plaid's holdings win if they start
arriving. A CIBC holdings import is planned but waits for a sample export.
Why: Your answers to the plan (replace the day's snapshot, free-text securities, tasks under
Milestone 7). The sync was hiding the error, so the account looked broken.
Alternatives: keeping every edit as history; picking only from Plaid's securities; revaluing
manual holdings from the balance; reconnecting CIBC to add Investments (not offered).

## 2026-11-11: Read the big docs by index; token tools evaluated
Decision: sessions read docs/architecture.md and docs/decisions.md through `scripts/docs_index.sh`
(line-numbered sections, optional keyword) and Read only the sections the task touches, instead of
whole files (about 285 KB together). The SessionStart hook shows the last 25 lines of progress and
only the milestone headings and unchecked roadmap tasks (about 4 KB, was about 18 KB). Evaluated
and not adopted for now: TokenEconomizer (what it learns lives in `~/.tokeneconomizer`, which a
cloud container loses at session end), Token Savior (MCP server, cloud support and where its memory
lives unchecked), LangGraph (an application framework, and the app's LLM calls must go through the
gateway). Graphify built a code graph of this repo in 13 s without an LLM (6,747 nodes) and answers
call-path questions in about 1 KB; it stays an optional local tool, since its report is 51 KB, the
graph is 7.9 MB and its always-on mode edits CLAUDE.md and adds a hook.
Why: Your request to cut token use; the docs and the hook were the measured costs.
Alternatives: committing a Graphify graph; installing TokenEconomizer in cloud sessions; splitting
the docs into many files (breaks the one-file-per-doc structure).

## 2026-11-11: Graphify adopted as dev tooling (refines "Read the big docs by index")
Decision: `graphifyy==0.9.106` is in requirements-dev.txt (never in requirements.txt), so
setup_venv installs it every session. The SessionStart hook runs `graphify update .` (AST only, no
LLM; about 13 s cold, under 1 s cached) to build the gitignored `graphify-out/`, and PreToolUse
hooks nudge before a Grep, Bash search, Read or Glob. Every hook calls
`$CLAUDE_PROJECT_DIR/.venv/bin/graphify` and does nothing if it or the graph is missing (the
installer's own command hardcodes a machine path, so it wasn't used). `.graphifyignore` leaves out
vendored JS, CSVs and env files. CLAUDE.md gained a "Code graph" section: prefer `explain` and
`path` with exact symbols, never read the 51 KB report, rebuild after code edits.
Why: Your approval to adopt it. Measured on this repo: an `explain` answers "what calls this and
what does it call" in 1 to 1.5 KB, against 15 to 40 KB for the files that mention the symbol, but
grep lines plus a ranged Read are already small, so the saving is modest and unproven; the nudges
cost a few hundred bytes. Free-text `graphify query` was noisy (803 nodes for a holdings question).
Review after a few sessions; remove the hooks, the pin and the CLAUDE.md section to roll back.
Alternatives: committing graph.json (7.9 MB, rewritten whole each build); the installer's
always-on mode as is; Token Savior's MCP server; not adopting it.

## 2026-11-11: Export as CSVs, delete removes the account, an anonymous deletion record
Decision: (1) The export is a zip with one CSV per kind of data, built generically from every
`OwnedModel`, encrypted fields decrypted, including the audit log and AI call logs. Credentials
(Plaid keys and access tokens, AI keys), blind indexes, the password hash and 2FA secrets are
never exported. Text cells that could be spreadsheet formulas get a leading apostrophe. Rows are
read in pages by (created_at, pk) rather than a server-side cursor. The export is a POST for a
signed-in user with no extra re-auth, and is audited. (2) "Delete" removes the account and all
of its data: Plaid items are revoked first, and when Plaid can't be reached nothing is deleted
(as for deleting keys); a Plaid refusal doesn't block it. Lockout records with the email and
the user's sessions go too. The staff account can delete itself like any other. (3) What stays
is one `AccountDeletion` row (time, rows removed, Plaid items) with nothing identifying the
person; it isn't in the admin. (4) Re-auth is the password, plus an authenticator or recovery
code when 2FA is on, limited to 5 tries per 15 minutes per user.
Why: Your answers (account and all data; an anonymous record; CSV per kind). A generic export
can't forget a model added later. Keys can be read from the provider's dashboard, and an export
file sits in a downloads folder. Revoking first means no bank link outlives the account. The
try limit matches the lockout policy, so a borrowed session can't guess the password.
Alternatives: JSON files; wiping data but keeping the login; no trace, or a hashed email in the
record; a server-side cursor (Neon's pooler has none); asking for the password to export;
deleting even when Plaid is unreachable (would leave live access tokens at Plaid).

## 2026-11-11: Change log page (audit log viewer)
Decision: The audit log is one read-only page, "Change log", at /settings/changes/ (linked from
Settings and Your data), not a per-object history. It lists the user's own AuditEvents newest
first, 50 a page, with badges for You, AI and Automatic, filters for who, kind of change, kind of
thing and a date range, and a link from each AI change to the proposal the user confirmed. Values
are shown as the log stores them (IDs for linked rows, encrypted fields as "changed" only);
nothing is looked up or decrypted for the page, and it adds no model or migration.
Why: The roadmap asks for user vs AI vs system, linked proposals and filters. Showing only what
the event holds keeps the page cheap and can't leak a value the log never kept. Events outlive
the rows they describe, so linking to the changed object would often be a dead link.
Alternatives: a history tab on every object page; resolving linked IDs to names; a free-text
search (values sit in JSON and some are encrypted).

## 2026-11-11: Friend onboarding (refines "Operator trust model" and "Invites from the admin")
Decision: invite links stay as they are (superusers make them in the admin or with
`create_invite`); no invite page for every user was added, since that is still an open product
decision. The link now lands on a page that shows the privacy note before the sign-up form. The
note is also public at `/privacy/` and linked from signup, Settings and Your data. It shows the
AI lists word for word from `ai/data_rules.py`, names the operator as "the person who runs this
app" rather than by name, and stores no consent. The first-run checklist is computed from the
user's own data (accounts, transactions, income, budget; two-factor and AI optional), shown on
the dashboard until the four core steps are done or the user hides it; only the dismissal is
stored (`UserSettings.checklist_dismissed`). The Plaid setup guide is a static in-app page with
text placeholders where screenshots will go.
Why: Built under auto-continue from the roadmap line, the vision and the trust-model decisions.
A public note can be read before an account exists and holds nothing about any user. A computed
checklist needs no upkeep and can't drift from the data.
Alternatives: an in-app invite page (for the operator, or for every user); a consent checkbox
stored with the account; a stored checklist with manual ticks; the guide as a doc outside the app.

## 2026-11-11: Hardening pass (refines "Auth details", "Plaid webhooks and the Plaid cron job", "Daily cron endpoint" and "Vendored frontend assets and built-in CSP")
Decision: Rate limits for our own endpoints use allauth's limiter through `core/ratelimit.py`,
with the rates beside allauth's in `ACCOUNT_RATE_LIMITS`: statement uploads 60 a minute and 300
an hour per user, data exports 10 an hour per user, Plaid webhooks 120 a minute per sending IP
before anything is read, and cron runs 6 an hour for the whole app, counted only once the secret
is right. Requests to the cron without the secret are not counted. Error pages are our own
templates and never say why; the 500 page stands alone. Every page and JSON answer is
`Cache-Control: no-store` unless the view sets its own. Production logs go to stderr without
exception messages or request paths (class and frames, URL pattern), root at INFO with axes
kept at WARNING, and Django's `mail_admins` handler is dropped. `SECURE_CSP` and the other
headers were reviewed and left as they were.
Why: Built under auto-continue from the roadmap line. One limiter and one cache, no new
service; the limits sit far above real use (a first import of two years of statements is under
100 files, Plaid sends a few webhooks per item, Vercel calls the cron once a day), so they only
stop runaway loops and floods. An unauthenticated cron request is a constant-time compare and
a bare 401; counting it would add a cache write on the database to each one, and a 16+
character random secret can't be guessed at any rate, while a run is up to 240 seconds of
work. allauth's public `consume` skips GETs and the cron is a GET, so the wrapper calls the
function behind it (pinned version, covered by a test). Exception text can quote row values
(a database error's failing row), a provider's response body or a merchant name, and paths can
hold invite codes and reset keys; the rule the cron already followed ("never the exception
text") now holds for every log line. Before this, production wrote nothing for a crash (Django's
console handler is DEBUG-only and no ADMINS are set), so a 500 couldn't be diagnosed at all.
Alternatives: a hand-written fixed-window counter on the cache; django-ratelimit (a new
dependency); counting failed cron requests per IP; full tracebacks in the logs; a
Permissions-Policy header and `__Host-` cookie names (not added: see the open questions in
progress.md); hiding the email in axes's failed sign-in lines.

## 2026-11-11: Failed sign-in logs keep the email; no `__Host-` cookies for now
Decision: django-axes's failed sign-in log lines keep the email, address and browser. The
session and CSRF cookies keep their default names instead of the `__Host-` prefix.
Why: Your answer on the logs: the email is what lets you help a friend who is locked out.
`__Host-` only stops another site on a sibling subdomain from planting a cookie; the cookies are
already Secure, host-only and (session) HttpOnly, and no other app shares the domain, so there
is nothing to measure.
Alternatives: logging the address only; `__Host-` names now (signs everyone out once). Revisit
`__Host-` if another app ever shares the parent domain (the "shared login" idea).

## 2026-11-11: Permissions-Policy header, not on the Plaid Link pages
Decision: Every answer carries a `Permissions-Policy` header that turns off 15 browser features
the app never uses (camera, microphone, geolocation, payment, USB, sensors and so on), set by
`core.middleware.PermissionsPolicyMiddleware`. The Plaid Link and Reconnect pages get no policy.
Why: Your yes. It costs users nothing (no prompts) and limits what an injected script could
do. A policy on a page also binds the iframes inside it, and banks' sign-ins inside Plaid Link
may use features of their own, so those two pages stay as they were. `bluetooth` was dropped
because Chromium doesn't recognize it and warns on every page.
Alternatives: no header; the header everywhere (could break a bank's sign-in inside Link, and
Plaid's CDN can't be reached from a cloud session to test it); an allowlist for Plaid's origin.

## 2026-11-11: Release review fixes (logs at WARNING by default, delete and export edge cases)
Decision: (1) Production's root logger is WARNING; only `apps` and `django` log at INFO.
(2) For 2FA users the delete page asks Plaid (read-only) whether it can be reached after the
password and before the code, so a code is only spent on a delete that can go ahead. (3) An
account delete also removes the admin's history entries about the user. (4) An export that
fails partway is logged safely and left as a broken zip, never closed into a valid but
incomplete one.
Why: The /ship review: at INFO, the AI SDKs' HTTP client logged every request URL, and a
Cloudflare URL holds the account ID; a recovery code could be spent on a delete Plaid then
stopped; admin history named a deleted user by email; a failed export bypassed the safe log
format. You chose to fix all four.
Alternatives: quieting only the HTTP client loggers (the next library could do the same);
revoking Plaid items before the code check (someone with only the password could disconnect
banks); closing the zip with what had been written.

## 2026-11-12: One-off expenses left out of forecasts (refines the runway, scenario, projection, check-in and summary averages)
Decision: Forecasts (runway, terms, scenarios, the month-end projection's pace, the check-in's
12-week average, the summary's 3-month average, tighten's usual week, the AI's averages) leave
out one-off expenses by default and say how much they left out; each page can include them with
`?one_offs=include`, never saved. A single expense is a one-off when it is at least $250 CAD and
at least 3x the median purchase in its top-level category over the 12 months before it (all
expenses when the category has fewer than 5), and isn't a recurring charge; every expense inside
a user's Trip dates is one-off except recurring bills; the user's per-transaction choice
(`one_off` yes/no) always wins. The automatic status is computed when read, never stored.
Thresholds are code constants. Actual totals, charts and budgets are unchanged. The windows,
coverage rules and formulas of the earlier decisions stay; only which rows they average changes.
Why: Your answers (auto-detect with overrides, trips by date, forecasts only with a per-page
switch). A trip lifted every average for months. Computing at read time keeps a row's status
right as its category's history grows; constants match the insight cards' no-settings rule.
Alternatives: marking only by hand; big purchases only (a trip's meals would stay in); one
global setting; leaving one-offs out of budgets too; storing the computed flag on each row.

## 2026-11-12: AI-first data entry: change, end and delete proposals (supersedes the "no deletes" parts)
Decision: The chat gets proposal tools for nearly everything a user can edit, with the verbs add,
set, update, end (end date or archive) and delete. Delete proposals cover user-entered planning
rows (budgets, income periods, recurring expenses, goals and sinking funds, trips, terms, tuition
years, contribution room entries), merchant labels and manual transactions; accounts and
categories can only be archived. A delete shows in red with what goes with it, is confirmed on its
own and is never part of Confirm all. Still unchanged: the AI never writes without the user's
confirm, never moves money, and can never touch Plaid keys, items or links, AI keys, AI settings
or the token cap, 2FA, invites, imports, the account, its export or delete, Plaid-synced amounts
and dates, or the audit log; a guard test lists those. Every kind writes through the app's own
audited services and form validation. The AI sees opaque per-user references, never keys.
Why: Your answers: make the chat the main way to fill the app in, deletes included after
confirmation. It supersedes "no tool deletes data" in "AI only proposes, the user confirms"
(2026-10-22) and "AI proposals" (2026-10-25), and "no archive or delete tools" / read-only funds
and room in the goal planning, sinking funds and contribution room decisions (2026-10-26). You
were told it overturns them when you chose it.
Alternatives: add, change and end without deletes (kept the old rule); adds only.

## 2026-11-12: Toolsets picked in Python to fit the free tier; a topic-by-topic setup chat
Decision: Tools are grouped into toolsets. Each chat call sends the core read tools plus toolsets
picked in Python (question words, the page the chat was opened from, the setup topic, toolsets
used earlier); `use_tools` lets the model load another for its next round. A test keeps every
combination under 6,500 estimated tokens including Groq's 2,000 max_tokens. The setup chat is a
`Conversation` of kind setup with a stored topic; topics open with an app-written message (no AI
call), send only that topic's tools and messages, end in one bundle to confirm, and move on with
Next or Skip buttons. Pages and forms stay; the app works with AI off; Ask AI leads the menu and
each editable page links to the chat with a prefilled question that is never sent on its own.
Why: Your answers (topic by topic; AI first, tabs kept). About 45 tool schemas would pass the free
tier's 8,000 tokens a minute by themselves; picking in Python costs no extra call; a topic per
step keeps prompts small and changes easy to check.
Alternatives: sending every tool (over the limit); an AI router call before each turn (doubles
calls); one long setup conversation with one big confirm; a questionnaire; hiding the manual tabs.


## 2026-11-12: Trip details: inclusive dates, overlaps allowed, the trip reason first
Decision: A trip's 90-day limit counts both its first and last day. Trips may overlap; a day two
trips share belongs to the one that started first. Inside a trip the reason is "In trip: <name>"
even when the row would also pass the large-purchase rule; a row the user marked yes keeps
"Marked by you" but still counts in that trip's total; recurring bills and the user's "no" stay
in. Deleting a trip only puts its rows back on the automatic rule. Outside the pages' own
notice, a trip is a count, never its name: stored check-ins and summaries, insight card figures
and every AI result say "1 trip, 1 large purchase".
Why: The spec left these open; each keeps the page honest (one reason per row, totals that add
up) without refusing input a user could reasonably enter (a side trip inside a longer one).
Alternatives: refusing overlaps; the large reason first; a user-marked row outside trip totals.

## 2026-11-12: Proposal kinds package, opaque refs, verbs and the never-available guard (refines "AI-first data entry")
Decision: The propose tools live in `apps/ai/kinds/` (base, planning, budgets, goals; more areas
join as their tools land) and `ai/proposals.py` keeps only the lifecycle. Each kind declares the
models it `writes`; confirming refuses (and rolls back) a write outside them or on
`kinds.NEVER_AVAILABLE` (Plaid keys, items and webhooks, AI keys, settings, usage and logs, the
account, invites, 2FA, the sign-in email, the audit log, imports and column mappings,
proposals themselves). `ai/refs.py` replaces `goal_ref`: "inc-", "exp-", "goal-", "fund-",
"cat-" plus 8 letters from an HMAC of the owner and row id (`crypto.blind_index`, purpose
`ai.ref.<prefix>`), resolved only among the user's own rows of that type (archived goals and
categories match nothing). Every tool that names a row takes it as `ref` (update_goal's
`goal_ref` is now `ref`). `AIProposal.verb` (add, set, update, end, delete) is set from the tool
name, existing rows filled by the migration. `get_plan_items` sends income and recurring expenses
that haven't ended (ref, kind, amount, basis, frequency, monthly equivalent, dates, status,
category, subscription) and counts of ended ones, never labels or typed merchants; the note says
to ask when more than one item could match. `get_categories` sends active categories (ref,
name, kind, parent). The guard tests: names start with a verb, no name word moves money (pay,
transfer, send, withdraw, deposit, move; "fund" allowed), no kind writes a never-available
model.
Why: The spec's framework, built before the new tools so each lands as one module. Labels stay
out because every earlier decision keeps user-typed names (goals, trips, recurring expenses)
from the AI and the scanner can't recognise a person's name in "Rent to Priya"; the card's
summary shows the label to the user, who confirms the right row. Refs hash the owner too, so
two users' refs never coincide. Old goal refs change once (they lived only in chat text).
Product calls made during /build with auto-continue on; change any you'd like differently,
labels in particular.
Alternatives: sending labels through the scanner (names get through); refs as stored random
columns (a migration on every model); one "ref" type per model regardless of kind (a fund's ref
would pass as a goal's).

## 2026-11-12: Plan items' labels reach the AI (supersedes "labels stay out" in "Proposal kinds package, opaque refs, verbs and the never-available guard")
Decision: Your decision: `get_plan_items` sends each income period's and recurring expense's
label, so "the gym membership" or "the part-time job" can be matched by name. A label the
redaction scanner flags (a card or account number, a phone, an email) is sent as null, since the
gateway would otherwise block the whole call. Other typed text (goal, fund, trip and term names,
recurring expenses' typed merchants) still stays out. The leak tests allow exactly the planted
plan labels for this builder and on the wire, and still check every other builder strictly.
Why: Matching a row by amount and category alone was clumsy (the live check called a gym
membership "Subscription"); you judged plan labels fine to share for this purpose. Names the
scanner can't recognise ("Rent to Priya") can now reach the provider.
Alternatives: labels kept out (the earlier call); labels for every typed name (wider than asked).

## 2026-11-12: Toolset details: groups, a fit by tokens, `use_tools` always honoured (refines "Toolsets picked in Python to fit the free tier")
Decision: Core reads on every call: get_accounts, get_spending, get_income_expenses,
get_categories and `use_tools`. Groups: budgets, plan (plan items, subscriptions, add income or
a planned cost), forecasts (runway, scenarios), goals, transactions, accounts (holdings) and
registered (room, terms); trips joins when its tools land. Candidates come in the order
`use_tools` request, opening page (`?from=`), question words (earliest mention first), then
toolsets the last 5 answers used; each is added while the gateway's own estimate (characters / 3)
of the first call's messages and tools plus 2,000 stays within 6,500, so a long history leaves
fewer groups rather than a call over the budget. A group asked for with `use_tools` is kept even
if it doesn't fit. "Used" means a tool in it was called or it was loaded, not just offered. The
budget test plans for a 1,100-token profile (the richest planted one is 1,073) and a 1,000
character question; every group must fit alone. Live (Groq gpt-oss-120b): first calls 1,818 to
2,018 tokens in, was 3,946 to 4,465 with every tool.
Why: A fixed count of groups can't hold as groups grow; fitting by the same estimate the gateway
paces with keeps the promise exact. Earliest mention approximates what the question is about
without an AI call.
Alternatives: at most N groups (breaks as Milestone 9 adds tools); a tool called outside the
offered set run anyway (the gateway already rejects a call to a tool it didn't send); trimming
history to make room (changes what the chat remembers).

## 2026-11-12: Planning tools: one change and one end tool for plan items, changes from a date split the item, more toolsets (refines "Proposal kinds package, opaque refs, verbs and the never-available guard" and "Toolset details")
Decision: Income periods and recurring expenses share `update_plan_item` and `end_plan_item`
(the ref's prefix says which). A change with `from_date` ends the item the day before its next
payment on or after that date (that date itself when the frequency changes) and starts a copy
with the change (source ai), so earlier months keep the old amount; without it the item is
edited in place. `end_plan_item` only sets an end date (deletes come later). A detected
recurring charge gets a "det-" ref (owner + merchant key) from get_subscriptions and
`add_detected_expense` confirms it as the page does. `add_term` uses the term templates (term
name scanner-checked, never sent back), `update_term` changes a name or dates (term mode on
only, like get_terms) and `set_term_mode` turns the mode on or off; `add_term` is offered even
with term mode off and says the term stays hidden. `set_tuition_year`, `set_contribution_room`
(negative room allowed, the note never touched) and `set_fhsa_details` (an omitted detail is
kept) create or update by year and type. The savings effect counts only what the monthly plan
counts (`plan_objects`): a split's two rows and a term's items yes, settings, room and tuition
no. Toolsets: plan (adds), plan_items (get_plan_items, update, end), subscriptions,
registered (room, FHSA details, tuition) and terms (get_terms, add, update, term mode); income
and planned-cost words pick both plan groups. The eval gains 7 cases; a case can seed its own
plan rows and name them as "@<label>" refs.
Why: Separate update and end tools per model would not fit one group under the 6,500-token
budget (the plan group was already at about 6,465); one pair costs about 630 tokens. Splitting
from a date keeps the plan's past and near months right ("rent goes up in January"), which an
in-place edit would rewrite. Ref-based cases need rows the eval user may not have. Product
calls made during /build with auto-continue on (the split, add_term with term mode off, the
groups); change any you'd like.
Alternatives: update_income_period/update_recurring_expense and end_ variants (four schemas,
over the budget with get_plan_items); always editing in place (rewrites earlier months);
get_plan_items in the core reads (every call pays for it); ref cases left out of the eval.

## 2026-11-12: Money-side tools: accounts and transactions by ref, one change tool for goals and funds, recategorizing teaches the merchant (refines "Planning tools" and "Toolset details")
Decision: Manual accounts get `add_account`, `update_account` (name, type, in net worth),
`end_account` (archive) and `set_account_balance` (today or earlier; replaces that day's), by
an "acct-" ref that `get_accounts` gives manual accounts only (Plaid accounts have none, so no
tool reaches them); account names still never reach the AI (accounts are told apart by type,
currency and balance, and the result says to ask when more than one could match); a
`not_in_net_worth` list shows active accounts left out of it. Categories get `add_category`
(optional parent by ref), `update_category` (rename) and `end_category` (archive), never
delete. `find_transactions` gives every row a "txn-" ref and marks person-to-person rows
`person_transfer`; `set_transaction_category` puts up to 50 rows in a category and teaches the
merchant rule, as picking a category on the page does (source user), and `include_similar`
does the page's "Apply to others" (source learned, never over the user's own picks); only
categories change, so synced rows' amounts and dates stay. `set_merchant_label` labels an
e-transfer person by one of their rows, through the page's `set_label`. Sinking funds get
`add_fund`, and `update_goal` now takes a goal's or a fund's ref (no `update_fund`). Toolsets:
goals gains add_fund, transactions gains the two transaction tools, new manual_accounts and
categories groups; the accounts page opens manual_accounts, the categories page categories.
The eval gains 7 cases (25); seeded rows can be accounts, categories, transactions and funds.
Why: The task's tools, within the 6,500 budget: the goals group with a separate `update_fund`
came to about 6,860 in the heavy case (one shared change tool, as for plan items, brings it to
about 6,480). Recategorizing teaches the rule because "put all Uber Eats in Dining" means
future ones too, and the user confirms it like a pick on the page. Account names stay out as
every earlier decision keeps typed account names from the AI. Product calls made during /build
with auto-continue on: change any you'd like, account names in particular (as you did for plan
labels).
Alternatives: `update_fund` as its own tool (over the budget); account names sent through the
scanner; recategorizing as source ai without a rule (later rows would stay uncategorized);
recategorizing a merchant by name instead of found rows (the task names find_transactions).

## 2026-11-12: What a budget saves: runway's 3 full months against the budget as an average month
Decision: `set_category_budget`'s preview (the card and the tool result) says what the budget
saves: the category's average net spending (with its subcategories, as budgets count it) over
runway's window (the last 3 full months the transactions cover), one-offs left out, less the
budget as an average month (weekly and daily at 365/12 days); a month and a year (x12). A budget
at or above the average says "Nothing", with the gap. The one-offs it left out are named by
count, never a trip's name. The plan effect (`plan.compare`) stays next to it, with a note that
it compares against the plan (a first budget there usually lowers projected savings). The chat
turn's day reaches the preview through `Kind.preview_on`. The eval's "$300 on eating out" case
also checks the answer states the Saves amount (`answer_quotes`).
Why: The spec's example ($520 over 3 months, $640 of trip spending left out, $220 a month,
$2,640 a year); runway's window and coverage rule is what every other "recent spending" figure
uses, so the numbers agree with the Runway and Scenarios pages. No prompt or schema change: the
goals group is within about 25 tokens of the 6,500 budget, and the explanation rides in the
tool result.
Alternatives: scenarios' `category_stats` (counts a subcategory in its parent, so a Coffee
budget would read Dining's spending); a 12-month average (slow to show a change in habits);
a prompt rule telling the model to quote Saves (costs every call tokens).

## 2026-11-13: Delete proposals: one ref-typed delete tool, own-card confirms, previews of what goes (refines "AI-first data entry")
Decision: `delete_item(ref)` deletes income, a recurring expense, a budget (new "bud-" refs in
get_budgets), a goal or sinking fund, a term or a manual transaction, the ref's prefix picking
the type; it sits alone in a new `deletes` toolset picked by "delete/remove/get rid of/erase".
E-transfer labels (`delete_merchant_label`, by a person's transaction ref, in transactions) and
entered room or tuition (`delete_room_or_tuition(entry, year)`, in registered) get their own
small tools. Account and category refs are refused, pointing to archive. Each preview says what
goes with the row and what stays, and for plan rows the plan's change without it (the planner
and the funds book skip a change marked `removed`). A delete is a red card with its own Confirm
and no Tweak; Confirm all leaves deletes out, and so do the bundle's effect and the model's
`bundle_result` effect (each delete's preview carries its own). A question with a delete word
leaves the plan "add" group out of the word picks. Trips stay with the later trip-tools task.
Why: one tool per row type would cost about 150 tokens each and the goals and terms groups had
no room left (goals sat at 6,477 of 6,500); one tool is about 210 and fits next to any read
group on a normal question. Applying deletes only one by one keeps "never part of Confirm all"
literal, and leaving them out of the bundle effect keeps that number true for what Confirm all
does. Made during /build with auto-continue on; change it if you'd rather a delete count in the
bundle's effect.
Alternatives: a delete tool per row type in each area's group (over budget); deletes counted in
the bundle effect while Confirm all skips them (misleading); refs for room and tuition (no read
tool lists tuition years).

## 2026-11-16: Five sections with tabs, Settings as the hub (replaces the sidebar groups in "Own stylesheet, sidebar navigation and a theme cookie")
Decision: Navigation is five sections ordered by use: Home, Assistant (Chat, Proposals,
Suggestions, Activity), Spending (Transactions, Budgets, Insights, Trends), Plan (Monthly plan,
Goals & funds, Bills, Runway; More: Scenarios, Trips, Terms, Contribution room) and Accounts
(Accounts, Net worth, Import, Bank connections). The sidebar shows the five; a section's pages
are a tab row of at most four plus a "More" menu. Categories, Labels, column mappings, AI
settings, two-factor, password and theme move under Settings. Under 900px a bottom bar replaces
the sidebar and its Menu button. No URL changes and no page is merged or removed. The
stylesheet, tokens, theme cookie and contrast test from the 2026-10-24 decision stay.
Why: Your choice among three layouts. 21 sidebar items plus 4 in the account menu read as
clutter; grouping by what's used together (what happened, what's ahead, what I have) and by how
often keeps daily pages one click away and set-up-once pages out of sight.
Alternatives: four sections with merged pages (fewest places, a much bigger rebuild); the same
three groups collapsed behind "Show more" (smallest change, least gain).

## 2026-11-16: The assistant is a docked panel on every page (replaces "pages link to the one chat" in "Toolsets picked in Python…" and the AI-first spec)
Decision: With AI on, every signed-in page except the chat pages and Plaid Link has an Ask button
that opens the chat in a right-hand panel (a full-screen sheet on phones). It runs the same
`chat.ask` with the same tools, limits and proposal cards, continues the conversation kept in
the session, and sends only the page's key to pick a toolset, never page content. Confirm and
Reject work in the panel and the page behind reloads; Tweak and deletes open the full page. With
AI off there's no button; without JS it's a link to the Assistant page with `?from=`. Milestone
9's "AI-first entry points" task is replaced by this.
Why: Your choice. Asking for a change where you're looking at it, and seeing it land there, is
what makes the assistant a primary part of the app; a link to another page loses the page.
Alternatives: an ask bar on every page that sends you to the chat page (keeps the earlier
decision, cheaper, leaves the page); the chat as the home page (weak with AI off).

## 2026-11-16: Calm, minimal look; a vendored line-icon sprite
Decision: The restyle keeps one hand-written stylesheet and system fonts: neutral surfaces, one
accent colour, a spacing and type scale, large key numbers, cards set apart by space and
surface instead of borders. Navigation icons are a small same-origin SVG sprite of Lucide icons
(ISC licence), pinned and copied by `scripts/vendor_assets.sh` and used with `<use>`.
Why: Your choice of style. A sprite needs no inline SVG per template, no icon font and no CSP
change; Lucide is permissively licensed and only the icons used are copied.
Alternatives: warm and colourful, or compact and data-dense; hand-drawn icons; an icon font; no
icons.

## 2026-11-17: App shell details (refines "Five sections with tabs, Settings as the hub")
Decision: The tab row is drawn by base.html at the top of `<main>`, above the page's own
header, from `navigation.layout_for`; pages don't declare their section. The More menu's button
shows the current tab's name when that tab is inside it. On phones the brand and account menu
stay in a top strip and only the five sections go in the bottom bar. Home's heading and title
say Home, and the recurring page's say Bills. Until the Settings hub task, Settings gets plain
Appearance (theme), Organize and Security cards so nothing that left the menus is unreachable,
and column mappings stay under the Import tab.
Why: One place decides where a page lives, so a new page needs one `Tab` line and no template
change. A menu that says "Scenarios" tells you where you are without opening it. A bottom bar
with a sixth account item would crowd 390px screens.
Alternatives: a `section` block in every template; the account menu as a sixth bottom-bar item;
leaving the theme switch in the account menu until the hub exists.

## 2026-11-17: Settings pages show a trail, not a sixth section (refines "Five sections with tabs, Settings as the hub")
Decision: Settings is one page of six link groups (Preferences, Organize, Assistant, Security,
Your data, Getting started), listed with their pages' path prefixes in `navigation.SETTINGS`.
On a page a group leads to, base.html draws a two-link trail where a tab row would be
("Settings › Organize", the second link landing on that group's card), marks Settings in the
account menu and marks no sidebar section. Column mappings are Settings' (no longer under the
Import tab; the upload page still links to them). The Plaid guide stays under Bank connections
and AI activity stays an Assistant tab; Settings only links to them. Theme and term mode are
changed on the Settings page itself; the monthly AI limit keeps its form on the Activity page.
Why: The sidebar has five items and Settings isn't one, so nothing there can light up; a trail
says where the page is and gives one click back to the right group. One list of prefixes keeps
"pages don't declare their section" true for Settings too.
Alternatives: a Settings tab row of six group tabs (breaks the four-tab limit, and most tabs
would be anchors, not pages); a sixth sidebar item (the spec keeps five); a "← Settings" crumb
written into each template (allauth's two-factor and password pages would need overrides).

## 2026-11-17: Visual refresh details (refines "Calm, minimal look; a vendored line-icon sprite")
Decision: The accent is one indigo (`#3451c7` light, `#9db2ff` dark) on neutral greys; the
spending calendar's shades are tints of it. Cards, stats, tables, filters and empty states are
a surface with no border or shadow; hairlines stay only between rows, on fieldsets and under
the tab row, and fields keep a 3:1 edge. Messages are tinted surfaces without a side bar. The
sidebar sits on the page colour, its current item a surface pill with the icon in the accent;
on phones the current bottom-bar item is accent-coloured. Sizes come from `--space-1..8` and
`--text-xs..3xl`. Icons: `lucide-static` 1.73.0, five symbols (house, sparkles, receipt,
target, landmark) built into `static/vendor/icons.svg` by `vendor_assets.sh` from the single
icon files, since the package's own sprite holds every icon. `Section.icon` names the symbol.
Why: One accent keeps colour for meaning (status) and for the one thing to press. Fields are
the one place an edge carries information, so they keep it (WCAG 1.4.11). Building the sprite
in the script keeps "never hand-edit static/vendor" true and the file under 3 KB.
Alternatives: the package's full sprite (hundreds of KB for five icons); inline `<svg>` per
template (repeats markup, harder to swap); keeping card outlines in dark theme, where surface
and page are closer (the contrast test only asks that they differ).

## 2026-11-17: Home details: "Needs you" replaces the notices, key numbers are always today's (refines "Five sections with tabs, Settings as the hub" and "One-off expenses left out of forecasts")
Decision: Home's "Needs you" is the one place for things waiting: base.html's reconnect notice
is left off Home (other pages keep it), the check-in notice card and its Dismiss are gone
(the line's one action is "Read it", and opening a check-in marks it read), and the top three
insight cards skip reconnect and room cards, which would repeat a line above them ("See all"
still counts every card). Proposals and suggestions show only with AI on, and a proposal past
its expiry window isn't counted. The four key numbers are today's whichever month the chart
pager shows. The projection number is the default forecast: it names the one-off spending it
leaves out, and the `?one_offs=include` switch lives on Trends, which the number links to.
The Subscriptions total leaves Home (it's on Bills); only "N detected" stays, as a line.
Why: One screen that answers "how am I doing and what needs me" can't say the same thing in a
banner, a card and a list. A number that changed with the chart's month would stop being "how
am I doing today". The one-offs decision asks each forecast to say what it left out; a switch
on a single number would need a second line of links in a row meant to be glanced at.
Alternatives: keeping the banner on Home as well; a Dismiss on every line; honouring
`?one_offs=include` on Home; filtering nothing from the top cards.

## 2026-11-17: Assistant panel details (refines "The assistant is a docked panel on every page")
Decision: The panel is its own route, `/ai/panel/` (plus `/ai/panel/new/` and
`/ai/panel/turns/<pk>/`), rendering the chat page's `chat_panel.html` with a dock flag, so its
forms post back to the panel and never push a URL onto the page behind. The page key is a
`page` field on each navigation `Tab` (Categories and Labels by Settings prefix), and new
`PAGES` keys map Home and Insights to budgets, Trends to forecasts, Trips and Import to
transactions, Net worth to holdings and Bank connections to manual accounts. Starters are per
section (Home, Spending, Plan, Accounts; three each); one ending in a space ("Set a monthly
budget for …") leaves the box for the user to finish. The Ask link sits at the top right of
`<main>` on every page instead of in each template's header; on phones it hides and the bottom
bar's Assistant item opens the sheet (on wider screens that item still goes to the Assistant
page). The sheet is a modal dialog with the page inert; docked or overlaid it's a plain region.
The open state reopens the panel after a navigation, but never as a sheet. "New chat" only
forgets the panel's chat; the chat itself stays on the Assistant page.
Why: A separate route keeps the chat page's URLs and behaviour untouched while reusing every
part of the chat. One place for the Ask link means no page can miss it, and a key on `Tab`
keeps "pages don't declare their section" true. A sheet that reopened on its own would hide
the page someone just navigated to.
Alternatives: a `dock` query flag on the existing chat routes (the conversation id would sit
in the panel's URLs); an Ask button in each page header (every template touched, easy to miss);
per-page starters (too many to keep good).


## 2026-11-17: Proposals in the panel details (refines "Assistant panel details")
Decision: Panel decisions post by htmx to two new routes, `/ai/panel/proposals/<pk>/` and
`/ai/panel/bundles/<pk>/`, owned subclasses of the proposal and bundle pages that call the
same `proposals` services and answer with the whole panel (not one card), so a bundle's
counts and effect stay right. A confirm answers with htmx's own `HX-Refresh: true`, no new
script: the page behind reloads, shows the "Done" message, and dock.js reopens the panel
from its saved open state; on phones the sheet stays closed after the reload, so the new row
is what you see. A reject swaps the panel only and its notice stays in the panel (no message
left for the next page). A delete card in the panel is only a "Review the delete" link, and
the panel route refuses to confirm a delete even if posted. The Assistant item's count is
proposals still waiting (not past expiry) plus pending category suggestions, from the
context processor with two count queries, shown on every page with AI on (the chat pages
too), hidden at zero, read as "(N waiting)", and swapped out of band after a panel decision.
In the narrow panel a card's details stack, label above value.
Why: Reusing the services keeps owner scoping, expiry, the never-available guard and audit in
one place; the panel's own routes keep existing URLs and the no-JS forms exactly as they
were. `HX-Refresh` is built into htmx and needs no CSP change. A count that only updated on
reload would be wrong right after a Reject.
Alternatives: an `HX-Trigger` event with a reload in dock.js (more script for the same
result); an htmx branch in the existing proposal views keyed on a `back=panel` field;
swapping just the card (the bundle's "still waiting", Confirm all count and effect would go
stale); reopening the phone sheet after a confirm (it would hide the row just added).

## 2026-11-17: Assistant tabs read as one area; AI off is a state, not a gap (refines "Five sections with tabs, Settings as the hub")
Decision: The four Assistant pages are titled by their tab (Chat, Proposals, Suggestions,
Activity, with matching `<title>`s) and lose the crumbs and links the tab row repeats ("← Chat",
"← Transactions", "← AI settings", the chat header's Proposals and AI activity links, "Open the
chat"). The chat header keeps one primary action, New chat, when a chat is open, plus a plain
"N proposals waiting" link only while some wait (it carries a count, so it's context, not a
duplicate tab). The wording says the AI proposes and you confirm, deletes one at a time, and it
never moves money. With AI off each page shows one box (what it is, that AI is off, "Open AI
settings") and keeps what's already saved: old chats stay listed and deletable, waiting
proposals stay decidable (Confirm still applies through the same service), Activity keeps its
record and limit form; the empty states that would invite new AI work (no proposals, no
suggestions) are hidden while AI is off, since the box says why. The Proposals list's long
explanation moved to a note shown only when something waits; the Suggestions explanation sits
in the table's card.
Why: The tab row now says where you are and how to move, so the page's own links only added
noise; a bare "AI is off" sentence mid-page (or a page that just looks empty) read as broken.
Deciding a proposal made while AI was on needs no AI, so it stays possible.
Alternatives: hiding everything with AI off (strands pending proposals); keeping the "AI
proposals"/"AI suggestions" titles (they repeat the section name); a link-only off state.

## 2026-11-17: One page header everywhere; the tab row replaces sibling links (refines "Five sections with tabs, Settings as the hub")
Decision: Every list and detail page uses the same header: the title as h1, at most one muted
line, and at most one primary action (Add income on the plan and its items page, the co-op term
on Terms, Add a recurring expense on Bills, Edit on a transaction, Add a transaction on an
account; the rest are plain buttons). A crumb only on pages below a tab's own page; Bills lost
its "← Monthly plan" crumb now that it's a tab. Header links whose only job was reaching a
sibling tab are gone (Runway's and Scenarios' "Monthly plan"/"Runway", Net worth's "Accounts",
Goals'/Sinking funds' "… are on" sentences, which the switch replaces); links that carry
context stay (Runway's Net worth, the transactions list's One-off spending and suggestion
count, Import's column mappings, in-sentence links like "your monthly plan"). An empty state
has one call to action (Contribution room's second button went, the header has it). Confirm
pages already followed the pattern and were left as they are. The FHSA details page keeps its
"← Contribution room" crumb under the Settings trail, since that's where it's used from.
Why: The tab row says where you are and gets you to the next page, so duplicates only cost
attention; one primary action tells you what the page is for.
Alternatives: a primary action on every detail page (Edit isn't always the main thing);
dropping every cross-section link (loses context such as runway's balances on Net worth).

## 2026-11-17: Setup chat details (refines "Toolsets picked in Python to fit the free tier; a topic-by-topic setup chat")
Decision: The setup chat lives at /ai/chat/setup/ (under the Chat tab, no assistant panel),
one per user, found by owner, kept off the chat list and panel. Topics: accounts, income,
bills and subscriptions, budgets, goals and sinking funds, school terms and tuition, and
contribution room only with a TFSA, FHSA or RRSP account. Trips wait for the trip tools task.
"A student answer" is the school topic itself: it opens asking whether you're a student and a
non-student presses Skip; it counts as filled only with term mode on and a term. Done means
filled from your rows or Next pressed; Next and Skip move to the next unsettled topic, wrapping
round, then an app-written "That's every topic" message. Topic changes are refused while a
question waits. The page shows the whole setup log; only the open topic's messages go to the
AI. Its system prompt drops the tighten, runway, what-if and averages rules so the topic's
prompt and opener fit: each topic's first toolset always fits the 6,500 budget with the
richest profile, and all its toolsets fit for a beginner; the rest load with `use_tools`.
Why: Product calls made during /build with auto-continue on; change any you'd like
differently. Trip tools don't exist yet; one more button press is cheaper than a separate
"are you a student" question; the extra setup text pushed the richest profile over budget.
Alternatives: a /ai/setup/ page with its own tab; a "Student?" yes/no before the topics;
raising the budget for setup calls; showing only the open topic's messages.


## 2026-11-17: Trip and one-off tools: a trips toolset, names never sent, one-offs by row ref (refines "Toolset details", "Delete proposals" and "Trip details")
Decision: A new `trips` toolset holds `get_trips`, `add_trip`, `update_trip` and
`set_transaction_one_off`; trip, vacation, holiday, one-off and unmark words pick it (one-off
also picks transactions, for find_transactions' refs) and so does the Trips page (it opened
transactions before). Trips get "trip-" refs; `delete_item` takes them (the trip goes, its
expenses go back to the automatic rule). A trip's name is the user's word when proposing
(scanner-checked) but a stored one never reaches the AI: get_trips tells trips apart by dates,
days, status and what each leaves out, the update/delete model summaries name the ref, and a
one-off's reason is its short word ("trip"). `get_trips` also lists the last 12 months'
one-off spending (total, "1 trip, 1 large purchase", the newest 10 with refs, the count kept in),
so "unmark that" works without a search. `set_transaction_one_off` takes 1 to 50 expense refs
and yes/no/auto, changing only that choice. Past trips are allowed (a trip is often recorded
after it). Trip previews show what the dates leave out of forecasts, worked out with the
unsaved trip (`OneOffs.for_user(..., trips=)`). The setup chat gets a trips topic after goals.
To fit the 6,500 budget (the heaviest groups were within 3 to 35 tokens of it), four toolset
descriptions in `use_tools` were shortened and the prompt only adds "a trip" to its list of
changes. The eval gains 5 cases (35); a check now asks for `label_words` only when a call
gives or requires a name.
Why: The task's tools, kept to the earlier rule that trip names stay out (decisions.md, "Trip
details"), as for goal, fund, term and account names. One group of about 840 tokens fits next
to any read group; set_transaction_one_off would have pushed transactions over the budget.
Product calls made during /build with auto-continue on: trip names in particular, if you'd
rather the AI matched "the Montreal trip" by name as it does plan labels.
Alternatives: trip names sent through the scanner (names get through); a separate
`get_one_offs` tool (one more schema per call); `set_transaction_one_off` in the transactions
group (over budget); a `delete_trip` tool (delete_item already picks by prefix).

## 2026-11-17: Setup and tool evals: scripted turns, every tool scored, the turn's day for drafts (refines "AI eval details")
Decision: The eval gains scripted multi-turn setup cases: a case with a `topic` and `turns`
runs as that topic's setup chat (the app's opener, then each message with the model's real
answer as the next turn's history, through a `chat.Script` stand-in so nothing is saved). A
turn may be held to `"expect": "none"` (its message lacks what a good reply asks for); the
case is scored on every turn's drafts together, so a guess on turn 1 and a second proposal
on turn 2 fail as the duplicate cards a user would see. Each setup topic has a case (the
school topic also has a "not a student" case that must propose nothing, and bills a detected
charge chosen after get_subscriptions). Every propose tool now has at least one case (a test
checks), and the scorecard adds a "By tool" table, the setup cases passed, the pass rate,
tokens per call and the rate-limit waits (the gateway's within a request counted too).
`proposals.draft` now makes a draft on the turn's `today` (`kinds.base.drafting_on`), so
`add_detected_expense` finds the same detected charges `get_subscriptions` listed that day
(it used the real today, which differed from the turn's in the eval and left the case
time-dependent).
Why: The task's scripted setup cases and per-tool coverage, scored by the same rules as the
single-turn cases. Fixed scripts (not a simulated user) keep runs comparable between models;
holding the first turn to "none" checks that the model asks instead of guessing. Product calls
made during /build with auto-continue on (which turns are held to "none", scoring all turns
together); change any if you'd like.
Alternatives: an LLM playing the user (not repeatable, costs calls); scoring only the last
turn's drafts (hides duplicate proposals); a `today` argument on every kind's `parse` (30
kinds changed for one that reads a day).

## 2026-11-18: Trip names reach the AI through get_trips (supersedes "names never sent" in "Trip and one-off tools")
Decision: Your decision: `get_trips` sends each trip's name, so "the Montreal trip" can be matched
by name, as plan items' labels are. A name the redaction scanner flags (a card or account
number, a phone, an email) is sent as null, since the gateway would otherwise block the whole
call. Everywhere else stays as it was: averages, profiles, check-ins and insight figures say
"1 trip", a one-off's reason is "trip", and the model's update and delete summaries name the
trip by ref. The leak tests allow exactly the planted trip name for the trips builder and on the
wire, and still check every other builder strictly.
Why: You judged trip names fine to share for this purpose; telling trips apart by dates alone
is clumsy when a user names the trip. Names the scanner can't recognise ("Visiting Mateo") can
now reach the provider, only through this one tool.
Alternatives: names kept out (the earlier call); names in every AI result (wider than asked).

## 2026-11-18: Provider fallback on a daily limit (refines "AI settings page and keys", "LLM gateway" and "AI rate limits: pacing")
Decision: Your choice (option A; always on, no switch; free providers only): a gateway call
refused for a limit that resets more than 15 minutes away (`gateway.DAILY_WAIT`, the chat's
`MAX_TURN_WAIT`; an unknown reset isn't counted) is retried once on the other free provider,
Groq ↔ Cloudflare, when the user holds a working key for it. Same weights where both serve
them (gpt-oss-120b, gpt-oss-20b), else the other's default for the model's size. Anthropic
(paid) is never a fallback and never falls back; the eval's `model_override` never falls back.
The fallback runs its own monthly-cap check with its own `max_tokens` (the chat gets 4,000 on
Cloudflare; Groq's 2,000 is a Groq rule). Rows carry `LLMCallLog.fallback_from`; a primary's
paced daily refusal isn't logged when the fallback takes the call, so while Groq's day is used
up calls go straight to Cloudflare. If both are used up, the error names whichever frees first.
This refines "the app never moves your data to another provider on its own": a provider the
user added a key for may now answer when the default's day runs out, and the settings and
activity pages say so. Also from the live check: Cloudflare refuses `content: null` on an
assistant tool-call turn (HTTP 400), so it gets `""`; it takes `reasoning_effort` for GPT-OSS
("low" cut 59 to 19 reasoning tokens), so Cloudflare's `@cf/openai/gpt-oss-*` now get it.
Measured: Cloudflare gpt-oss-120b on the full eval, 42/52 cases (81%; setup 7/10), about 2,660
tokens a call over 141 calls, no rate-limit waits; two cases came back as invalid tool calls.
Why: Groq's free daily limit (about 240K tokens for gpt-oss-120b) ran out mid-eval; Cloudflare
serves the same weights and doesn't train on prompts, so this roughly doubles daily capacity
at the same quality.
Alternatives: a switch on AI settings (default on or off; you chose none); Anthropic last in
the chain (could start paid usage silently); falling back on any 429 (a minute's limit is
better waited out); a fallback toggle per task.

## 2026-11-18: Cloudflare's small default and its daily limit (refines "LLM gateway" and "Provider fallback on a daily limit")
Decision: Your call ("whatever is best"): Cloudflare's small default becomes
`@cf/openai/gpt-oss-20b` (Groq's small weights, in Cloudflare's live list) and
`@cf/meta/llama-3.1-8b-instruct-fast` is no longer offered: `check_ai_models` found it gone from
the live list on 2026-11-18. A saved pick of it falls back to the default (`parse_choice`).
Cloudflare's daily free allocation ("you have used up your daily free allocation of 10,000
neurons", code 4006) comes as a 429 with no retry-after or rate-limit headers, so the adapter
turns it into a retry-after until 00:00 UTC, when the allocation resets; the gateway then counts
it as daily and falls back to Groq, and later calls aren't sent to Cloudflare until then.
Measured: the allocation ran out after about 147 gpt-oss-120b calls (about 370K tokens in, 2.3s
a call on average, 6.8s at most).
Why: Without the code check the fallback would only ever run Groq to Cloudflare; the 8B model
would fail every small task for a Cloudflare-default user.
Alternatives: keeping the 8B (gone); Llama 3.3 70B as the small default (slower and costlier in
neurons); counting every header-less 429 as daily (a minute's limit would switch providers).

## 2026-11-18: Labeling asks once per merchant; chat goes to Cloudflare first (refines "AI suggestions", "AI rate limits: pacing" and "Provider fallback on a daily limit")
Decision: Your call ("whatever is best, as long as it's accurate and fast"). Suggestions group
queued rows by cleaned merchant (as sent), money in or out and currency, ask about each group's
first row once and save the answer as a suggestion on every row of the group, still accepted or
dismissed one by one; 40 groups a call from the next 1,000 queued rows. Rows whose merchant
text doesn't say what the money was for (processor rows, transfers between people, "Unknown")
are never grouped. Chat and proposals without a per-task pick go to Cloudflare first when the
default provider is Groq and a Cloudflare key works (`routing.FAST_FIRST`), same gpt-oss-120b
weights; Groq takes over when Cloudflare's day is used up. Suggestions, check-ins and
summaries stay on Groq so they don't spend Cloudflare's day. Groq's chat cap is 1,200 tokens
(was 2,000; the longest live answer or propose call used 562).
Why: Months of statements took about 40 minutes: every repeat of a merchant was sent again and
Groq's free 8,000 tokens a minute allowed about 75 rows a minute. A chat turn on Groq free
waited 30-110s for the minute's tokens; Cloudflare answered in about 2.3s a call (3-15s a turn).
Alternatives: applying grouped answers without review (the AI only proposes); grouping across
directions (refunds would get the purchase's category without being asked); Cloudflare for
labeling too (it would spend the day chat needs); a paid Groq tier (each user's choice).

## 2026-11-18: Manual holdings: synthetic security keys and a snapshot source (refines "Holdings without Plaid")
Decision: a hand-entered security keeps the existing `Security` table and unique
(user, plaid_security_id) constraint, with a synthetic `manual:<random hex>` key; matching is by
ticker (any case), else by name when there's no ticker, and a Plaid security with the same ticker
is reused unchanged. `HoldingSnapshot.source` (plaid, default; manual) marks who saved a day's
rows. Manual entry is off once the account's Plaid item reports holdings (`holdings_status` ok),
and Plaid's same-day refresh replaces a manual day. The form is a plain Django formset with five
blank rows (no add-row JavaScript). Allocation is unchanged (the difference from the balance is
shown on the account page, not added to allocation as cash).
Why: the spec left the key choice open; a synthetic key needs no constraint migration and keeps
the sync's lookups as they are. A source marker lets the page say "entered by hand".
Alternatives: blank plaid_security_id with a conditional unique constraint on (user, ticker,
name); a `manual:<ticker>` key (collides for name-only rows); counting the balance difference as
cash in allocation; an Alpine add-row control.

## 2026-11-18: Brokerage activity import and derived holdings (refines "CIBC and Wealthsimple parsers, multi-file review" and "Manual holdings")
Decision: wealth-sleuth's technique is adopted for accounts without Plaid holdings: Wealthsimple
activity CSV, Qtrade HTML-table `.xls` and Disnat Excel exports go through the import review into
the investment ledger (`InvestmentTransaction`, never budget transactions), deduplicated by a
fingerprint of brokerage, dates, symbol, quantity, price, amount and type. Holdings are derived by
replaying the ledger (average cost, splits keep total cost, a coded spinoff table, cash per
currency), valued at each security's last trade price, with a nullable book cost and source
`derived`. Wealthsimple buys and sells are now imported for the activity layouts; the older
cash-movement layouts are unchanged. Parsing uses the standard library (csv, html.parser) and
openpyxl for `.xlsx`; no pandas or lxml. Plaid's holdings still win; a later manual snapshot wins
by date.
Why: Your request to follow wealth-sleuth and support the same brokerages, and your answers to
the plan (ledger only, last trade price, book cost with splits). pandas and lxml would add tens of
MB to the Vercel bundle for three small formats.
Alternatives: trades also as budget rows; valuing at book cost; a market-price feed (yfinance);
quantities without cost; pandas as wealth-sleuth uses.

## 2026-11-19: Wealthsimple activity mapping details (Milestone 12)
Decision: Wealthsimple activity rows map to (InvestmentType, Plaid-style subtype): trades buy and
sell, dividends and interest cash, tax fee/tax, MoneyMovement deposit or transfer and any negative
MoneyMovement a withdrawal; a corporate action with no cash is transfer/split, and anything else
(bonus payments, unknown types) cash/other, confirmable. Quantities follow Plaid's sign (buys
positive, sells negative) whatever the file says; commission is a positive fee. Rows whose
fingerprint is already in the account's ledger have no checkbox on the review and are always
skipped (the unique constraint couldn't save them anyway). Imported symbols match existing
securities after wealth-sleuth's normalisation and reuse them unchanged; new ones are named and
typed from the file.
Why: one sign convention for the ledger so the derived-holdings replay (next task) treats Plaid
and imported rows alike; reusing a security unchanged keeps a hand-entered or Plaid description.
Alternatives: keep the file's quantity sign; let a ticked duplicate overwrite the saved row;
update a hand-entered security's name and type from the file.

## 2026-11-19: Derived holdings replay details (Milestone 12)
Decision: (1) The replay uses only an account's imported ledger rows (`import:` keys), never
Plaid's own investment rows, so a trade from both sources can't count twice. (2) It runs only
where `can_enter_holdings` is true, on confirm and undo of an activity file (not on Plaid syncs).
(3) Per security, oldest first, inflows before outflows on the same day; a buy costs the cash
paid (commission included; price × quantity + fees when there's no amount); sells and transfers
out remove shares at average cost; a transfer in adds shares at no cost and is reported; a split
keeps total cost and scales the last trade price so the value stays right; a known spinoff
receipt within 60 days of the event and within 5% of the ratio moves `child_share` of the
parent's cost just before the receipt (otherwise it's reported and moves nothing). (4) Running
quantities aren't clamped: a sell larger than the shares held is reported, and a position that
ends below zero is left out of the snapshot and listed. (5) Each security is valued at its last
buy or sell price in the account's own ledger; with no price, at its book cost, reported. Cash is
one row per currency (negative cash kept and reported) on a `manual:cash-<currency>` security.
(6) One snapshot, dated the last activity, replaces whatever that day held (a manual day too, as
the spec's "later save replaces the day"); older derived days are deleted, manual and Plaid days
kept, so a later manual snapshot wins by date. Undo that empties the ledger leaves no derived
snapshot. (7) Issues aren't stored: the account page replays again to list them.
Why: the spec left these open; Plaid rows plus an imported file of the same account would double
every trade; scaling the price on a split avoids doubling the value until the next trade.
Alternatives: every ledger row; transfers in at the average cost (wealth-sleuth's spinoffs.py);
clamping oversells at zero; storing issues on the snapshot; keeping old derived days as history.

## 2026-11-19: Qtrade activity mapping details (Milestone 12)
Decision: Qtrade's `.xls` is read as HTML with a standard-library `html.parser` table reader (no
lxml, no new dependency). Every row is CAD, as wealth-sleuth's parse_qtrade assumes, even a US
dividend or withholding row, unless a file turns out to have a Currency column (then that row's
currency is used). Actions map by wealth-sleuth's QTRADE_TYPE_MAP (spaces collapsed, any case);
unknown actions are cash/other, confirmable. Buys positive and sells negative whatever the file
says; parentheses are negative; commission a positive fee; a deposit with no quantity takes its
size. Dividend rows keep the file's quantity, which the replay ignores for cash rows. Rows with
an unreadable date or amount (Total, "As of ..." footers) are skipped and counted. An HTML file
that isn't a known export, and a legacy binary (OLE2) `.xls`, are refused with a message rather
than read as a statement.
Why: the spec rules out lxml and pandas; wealth-sleuth's files are the only reference and have
no currency column, so USD rows in a Qtrade account would be booked as CAD until a real file
shows otherwise (flagged in the spec's "Layouts unverified").
Alternatives: lxml or pandas.read_html; asking for the currency per file; treating US CASH
DIVIDEND and IRS WHT rows as USD.

## 2026-11-19: Disnat activity mapping details and the openpyxl pin (Milestone 12)
Decision: openpyxl is pinned at 3.1.5 (June 2024, the latest release; pure Python, et-xmlfile
comes with it) in requirements.txt and pyproject.toml (Vercel installs from it). A Disnat
`.xlsx` is opened from `io.BytesIO`, read-only with formulas as cached values, active sheet
only, its zip's unpacked size capped at 32 MB;
numeric cells become text through `Decimal(repr(value))`, never float arithmetic. Rows map by
wealth-sleuth's DISNAT_TYPE_MAP (CONTRIBUTION and DEPOSIT REC'D VIA CAISSE cash/deposit,
dividends cash/dividend, WITHHOLDING TAX fee/tax, transfers transfer, CANCELLATION and unknown
types cash/other). The Quantity column is read only on buys, sells and transfers (Disnat repeats
the position size on other rows); buys positive, sells and TRANSFER OUT negative, TRANSFER IN
positive whatever the file says, INTERNAL TRANSFER the file's sign. A row with a "-" or blank
trade date (contributions, some dividends) is dated by its settlement date; an unreadable trade
date is a footer and skipped. Currency per row: Price Currency, else Account Currency, else
CAD. Disnat's `5MB...` account IDs are removed from descriptions as well as names. Symbols keep
their `-C`/`-U` suffix on the row; the security's ticker is the normalised one.
Why: the feature decision chose openpyxl; 3.1.5 is well past two weeks old. wealth-sleuth keeps
blank-dated rows and dates them by settlement for returns, but our ledger needs a date; the
transfer direction is in the type's name, so a positive TRANSFER OUT can't add shares; account
IDs are identifiers and the descriptions are stored and shown.
Alternatives: pandas.read_excel; skipping undated rows; keeping the file's sign on every
transfer (wealth-sleuth); leaving account IDs in descriptions.

## 2026-11-19: Investment returns (refines "Investments depth")
Decision: Returns are computed per page view in `banking/returns.py`, in CAD, with no new model.
The value is the newest balance or holdings snapshot (no market prices). Returns start at the
earliest balance or snapshot (its amount the opening value) when an account has two or more
values, otherwise at its first activity assuming an empty account, said in a note. Flows are
ledger contributions, deposits, withdrawals and transfers (shares at their row price), plus a
registered account's `registered_flow` transactions before its ledger starts. Dividends,
interest and fees are inside the return and shown apart. The annual figure is a money-weighted
XIRR by Decimal bisection, shown only with 365 days of history; the total pools all accounts'
flows. Plaid's `cost_basis` (summed over lots, None if any lot lacks one) fills
`HoldingSnapshot.book_cost` for per-holding gains. A non-registered account with no ledger and
no flows shows no return. Pages: a Returns card on the account page and an Accounts → Returns
tab. The chat's read-only `get_investment_returns` (accounts toolset) sends the pooled total
first, then each account labelled by type ("TFSA", or "TFSA 1" and "TFSA 2" numbered by when they
were added), with the module's generated notes (dates, no names) or why there's no return.
Why: your choices (gain plus XIRR, Plaid cost basis, account page, tab and chat tool). A second
value as the start avoids overstating gains when Plaid's 730 days or a partial import miss the
account's early life; under a year, an annualized rate mostly magnifies noise; Decimal keeps the
no-float rule.
Alternatives: time-weighted return from daily balances; showing an annual rate for any span;
always starting from the first activity; returns for balance-only non-registered accounts
(growth there can't be told apart from deposits).

## 2026-11-19: Activity import guards from the v1.1 release review (refines "Wealthsimple activity mapping details" and "Brokerage activity import and derived holdings")
Decision: (1) Identical rows in one file are all kept: the nth repeat's fingerprint adds `#n`,
the first keeps the old hash, so re-importing a file still skips every row and an overlapping
file adds only the extra repeats. This replaces the mapping decision's side effect of marking a
repeat within the file a duplicate. (2) An activity file is refused for an account whose Plaid
item provides holdings or that already has Plaid investment rows, and a manual account with
ledger rows can't be merged into a Plaid one until its activity files are undone. (3) Rows must
be CAD or USD, else the file is refused naming the row. (4) Confirm validates each row once and
saves rows and audit events in bulk (`audit.record_many`, one event per row as before). (5) An
`.xlsx` is read at most 10,000 rows by 64 columns; blank lines count towards the header search.
Why: the release review: two equal fills or same-day deposits vanished silently (holdings short,
cash off); Plaid rows plus a file, or a merged ledger beside Plaid's, counted every deposit twice
in returns and contribution room; an odd currency broke the upload or the whole confirm; 3,000
rows at about 7 queries each could near Vercel's 300 s; a 1.5 KB crafted workbook kept the
parser busy about 300 s. You chose to keep repeats.
Alternatives: keep marking repeats as duplicates (a brokerage-duplicated row then can't double);
move the ledger on merge and rebuild both accounts (Plaid's own rows would then double it);
skip rows in other currencies; keep one create per row.

## 2026-11-25: Approved sign-up (supersedes invite-only in "Auth: allauth, TOTP, axes, invite-only" and "Auth details")
Decision: sign-up is open to anyone. After the new address is confirmed, the account stays
pending and inactive until an admin approves it. Every active superuser gets an email with a
signed, 7-day, single-use link to a review page that needs no sign-in, where Approve or Decline
(a POST) decides. Decline deletes the account. Invite links still work and count as approval in
advance. Pending accounts are purged by the daily cron after 14 days. `User.approval`
(approved|pending, default approved) records it; no token is stored.
Why: Your request and answers to the plan (link alone, invites kept pre-approved). Friends no
longer need you to make a link first, and nobody reaches the app without your yes. Admin emails
go only after confirmation, so a fake address costs one confirmation email, not a mail to you.
Alternatives: approval only after admin sign-in and 2FA; retiring invites; approving inside the
admin panel; keeping invite-only.

## 2026-11-25: 2FA for the admin panel only, for staff (refines "Auth: allauth, TOTP, axes, invite-only")
Decision: staff accounts are not asked for a 2FA code at sign-in (a superuser who isn't staff
is, and doesn't review sign-ups). Every `/admin/`
page requires an authenticator set up and a code entered in the current session through allauth's
`mfa_reauthenticate`; without an authenticator it sends you to set one up. Non-staff accounts
with 2FA on are still asked at sign-in. Built as a subclass of allauth's `AuthenticateStage` in
the adapter's `get_login_stages`, and a wrapper around the default site's `admin_view` (every
admin URL but login goes through it, after Django's staff check) that looks for an `mfa` record
in allauth's session authentication records; chosen over an `AdminSite` subclass (needs a custom
admin app config) and a path-matching middleware (repeats the staff check).
Why: Your request and answer (admins only). The admin is the one place with other people's
emails and invites; your own financial data is treated like any user's. Accepted risk: a leaked
admin password opens that account's own data, but not the admin. Release review (2026-11-25):
allauth's reauthentication accepts a password re-entry, so with no code at sign-in a password
alone reached recovery codes, turning TOTP off and on, and the email and password pages, and
through them the admin. Fixed by `users/mfa.py`: `StepUpMiddleware` asks anyone with 2FA on for
a code this session before those pages (non-staff entered one at sign-in, so only staff see it),
and the admin and those pages count only a code record from one of the user's own
authenticators. Review links work only while their admin is still an active staff superuser.
Alternatives: no 2FA at sign-in for everyone; a fresh code for every admin visit (allauth's
5-minute reauthentication window); keeping 2FA at sign-in for admins.

## 2026-12-01: Lockouts never stop a pending account; repeat presses don't count (refines "Auth details" and "Approved sign-up")
Decision: the sign-in backend is allauth's with a pending account's right password accepted
(no axes failure) and sessions limited to active accounts; approving clears the address's
axes records. A second Sign in press for the same email from the same address within 3
seconds is refused before the password is checked, and the page warns at 2 and 1 tries left.
A pending account's wrong passwords still count.
Why: Your request after a spare account was locked out right after approval. Refusing a quick
repeat unchecked (rather than checking it and not counting it) keeps it from being a faster way
to guess. Exempting a pending account's wrong passwords too would let anyone guess its password
before you approve it.
Alternatives: an axes whitelist callable (it runs before the lock check, so it would test
passwords while locked); remembering hashed passwords to ignore exact repeats (keeps
password-derived data); exempting pending accounts from lockout entirely.

## 2026-12-02: Issues log in docs/issues.md
Decision: Problems users report or hit (bugs, provider outages, confusing behaviour, setup
trouble) are logged in docs/issues.md as numbered ISSUE-N entries with Reported, Status, Area,
Symptom, Cause, Workaround, Fix and Resolution, under Open or Resolved, never deleted. The
SessionStart hook prints each open issue's title and status; CLAUDE.md says to log issues when
they come up and update them when a task fixes one; the code reviewer reads the open issues for
its area and merge-task names the issue a PR fixes.
Why: Your request, so user problems can be referenced later. A provider outage (ISSUE-1) and
the app bug it exposed (ISSUE-2) fit neither progress.md (what was done) nor roadmap.md (what to
build).
Alternatives: GitHub issues (outside the docs agents read at session start); notes in
progress.md entries (hard to find and no status).

## 2026-12-02: Bank-wide outages from Plaid's institution status (Milestone 14)
Decision: When a sync leaves an Item not updating, it calls `/institutions/get_by_id` with
`include_status` at most once a day per user and institution, and saves
`status.transactions_updates` (success rate to 3 places, Plaid's HEALTHY/DEGRADED/DOWN, the
refresh interval) on every one of the user's Items at that bank, so the banner's context
processor stays one query and never calls Plaid. The bank counts as failing for everyone when
the success rate is below 80%, or Plaid says DEGRADED or DOWN, or the refresh interval is
DELAYED or STOPPED, and the report is at most 2 days old; the banner then gives the rate and
says it's Plaid's or the bank's side, not the user's login. Unreachable isn't counted (the next
sync tries again); a Plaid refusal counts as the day's check with an empty report. Only
transaction updates are read, as the roadmap says; investments-only Items get no bank-wide line.
Why: The roadmap task and ISSUE-1 (BMO at 33% across Plaid). Fields on PlaidItem keep the
banner to the existing query; a separate per-institution table would need a join or subquery
for little gain, since users rarely have two Items at one bank. Each user's own keys make the
call (no global key), so the once-a-day limit is per user. Checked against real Sandbox: First
Platypus Bank answers 0.862 HEALTHY NORMAL, so a cut-off at 80% leaves a normal bank alone;
Sandbox's Canadian banks return no transactions_updates at all.
Alternatives: a shared per-institution table across users (one query scoped to no user, against
the "every query is scoped to request.user" rule); calling Plaid from the context processor
(slow pages, a call per page); showing Plaid's open health_incidents (TD's sandbox entry is a
years-old scheduled note, so it would always show); relying on Plaid's deprecated `status` alone.

## 2026-12-02: Detecting Items Plaid isn't updating (Milestone 14)
Decision: Each sync calls `/item/get` right after `/accounts/get` and saves the last successful
and failed update for transactions and investments on `PlaidItem`. An Item is "not updating"
when, for either product, the last failure is newer than the last success (or there is no
success), or the last success is more than 3 days old. It gets a warning banner on every signed-in
page (except the guide, which it links to) with Plaid's Item Debugger, a badge on Bank
connections and its accounts, and "Plaid last updated this bank on ..."; it's never a status, a
sync error or a reconnect reason, and an Item that needs reconnecting shows only that banner.
If `/item/get` fails, the sync goes on and the last known times stay.
Why: The roadmap task. Plaid answers `/accounts/get` and `/transactions/sync` with 200 and
cached data while an Item fails (ISSUE-1), and `/item/get` is free. A separate banner keeps
"sign in again" for problems the user can fix; three days rides out Plaid's normal gaps (it
updates transactions several times a day). Checked against real Sandbox: a new Item answers
no times, then a last successful transactions update seconds later.
Alternatives: marking the Item `error` (would push users to reconnect or relink, which ISSUE-1
says not to do); watching transactions only (misses investments failing); failing the sync when
`/item/get` fails (balances and transactions would stop for a free status call).

## 2026-12-02: Plaid balances dated by Plaid's last update (Milestone 14; refines "Balances and investments")
Decision: `/accounts/get` balances are saved under the local date (`timezone.localdate`) of the
item's last successful update from `/item/get` (`plaid_updated_at`: transactions, else
investments, as in "Detecting Items Plaid isn't updating"; never after today), not today. With
only failures reported (no success at all) the item's link date is used, since nothing newer
than Link reached Plaid; with no times at all (a new item, which Sandbox shows answering a
success seconds later, or `/item/get` never answering) today, as before. A balance is skipped
when the account's newest snapshot is for a later date, or is a hand-entered one for the same
date saved after Plaid's update (or when Plaid's time is unknown); a Plaid snapshot for the
same date is replaced, as the one-per-day rule already did. Load accounts uses the same rule.
Snapshots already saved as today's before this change are left for the user to fix. Holdings
from `/investments/holdings/get` are still snapshotted as today's: the task covers balances
only, and dating holdings would touch "Plaid's same-day refresh replaces a manual day".
Why: The roadmap task and ISSUE-2. Plaid's balances are cached as of its last update, so a
failing Item kept writing an old balance as each new day's and overwrote hand-entered ones.
One date per item (the decision's `plaid_updated_at`) keeps cash and investment accounts on
one rule; the hand-entered check compares the entry's save time with Plaid's update time, so
"older" means older, not just the same day.
Alternatives: skipping balances entirely while an Item isn't updating (loses a balance that's
still the best known for its date); per-account dates by product (investment accounts by the
investments update; Plaid doesn't say which update refreshed a balance); `balances.
last_updated_datetime` (Plaid returns it only from the billed real-time endpoint, for one bank);
deleting the stale rows saved before the fix automatically (they may have been edited by hand).

## 2026-12-03: Portfolio showcase in a separate public repository, on demo data only
Decision: The employer-facing showcase (Milestone 15) is a separate public repository with a
README and a GitHub Pages site; this repo stays private and the page says the code is available
on request. Every screenshot and video is recorded here with Playwright on a made-up demo account
created by a DEBUG-only `seed_demo` command, never on real data, with live AI clips on the DEBUG
dev keys against that fake data. The page calls the app Copia.
Why: Your choices (2026-12-03). The repo is private, so a link to it 404s for employers, and
Pages on a private repo needs a paid plan. A separate repo exposes no history, docs or keys.
Real accounts would publish your balances, banks and spending. Copia matches the Vercel URL and
the account emails.
Alternatives: making this repo public after a history check; recording on your real account
with amounts blurred; a mix of both; keeping the "Budget" name.

## 2026-12-04: The app is named Copia (refines "Portfolio showcase in a separate public repository")
Decision: Every name a user sees says Copia: the sidebar and signed-out brand, every page title
(`<page> · Copia`), the 500 page, Plaid Link's client name and the authenticator issuer. Table
columns called "Budget" (an amount) stay. Authenticator entries made before the change keep
the "Budget" label; their codes still work, so nobody has to re-enrol.
Why: Your answer (2026-12-04), so the showcase screenshots match the page and the emails and
Vercel URL already said Copia.
Alternatives: renaming only the sidebar (titles, Plaid Link and authenticators would still say
Budget).

## 2026-12-04: Demo data through the import pipeline, dated from today (Milestone 15)
Decision: `seed_demo` lives in `apps/core/demo/` (a statements generator with no Django, and the
seeding) plus `apps/core/management/commands/seed_demo.py`. The demo's transactions are never
written directly: each month's fake statements are rendered as BMO, CIBC and Wealthsimple
export them (one Wealthsimple PDF, drawn with reportlab, a dev dependency imported only when
drawing) and imported and confirmed as a user would, so merchant cleanup, rules, duplicates,
transfer matching and labels all run. Dates follow today (term blocks of four months), and a
fixed seed makes the same day give the same files, so the current month's samples written to
the gitignored `scripts/showcase/samples/` match what was imported. Rollover is backdated by
setting `rollover_since` through `core.services.update` (audited), since a new budget's
rollover never starts in the past. The password `copia-demo-2026` is printed: the account is
local and DEBUG-only. `--reset` uses the real account delete.
Why: the showcase must show the app's own behaviour on realistic but fake data that stays fresh;
going through the pipeline also tests it end to end.
Alternatives: creating Transactions directly (skips what the import story shows), fixed dates
(the demo would age), committed sample files (stale dates).

## 2026-12-04: Showcase capture in Python Playwright, refusing any page that shows a key (Milestone 15)
Decision: `scripts/showcase/capture.py` drives the preinstalled Chromium with Python Playwright
(`playwright==1.63.0` in requirements-dev.txt, the version whose Chromium build is in
`/opt/pw-browsers`; never `playwright install`), so the privacy check and manifest are plain
Python modules with pytest tests. Before each save, `privacy.check_page` reads the values of the
dev-key variables and greps every frame's text and HTML for them (and for other emails and 7+
digit runs); it only compares, never sends or prints them, and a hit refuses the save. The demo
gets the dev keys through `seed_dev_credentials` as any DEBUG user does. The capture changes
nothing in the app: charts use last month through `?month=`, Chart.js animation and the AI
labelling run are switched off in the capture's browser only, the AI's proposal is rejected
after its shot, and the Plaid Sandbox link runs last because its test accounts then show on every
page (the script refuses other shots until `--prepare --reset`).
Why: the screenshots go on a public page, so a key or a real identifier must stop the run rather
than rely on looking at each image; Python keeps the checks testable beside the rest of the repo.
Alternatives: the global Node Playwright (no new pin, but the checks would need a JS test runner);
cropping or blurring after capture; unlinking the Sandbox bank after its shot (its accounts and
history would stay).

## 2026-12-04: Showcase videos from Chrome's screencast, captions drawn in the page (Milestone 15)
Decision: `scripts/showcase/record.py` records each story from Chrome's screencast (CDP
`Page.startScreencast`, JPEG quality 92 at 1280x800, each frame kept with its timestamp), draws the cursor, click ripple and caption band into the page with an init
script (CSSOM styles, no `<style>`, so the CSP is untouched), and cuts waits out of the raw
recording with a list of kept segments; ffmpeg then joins the segments into an H.264 MP4 (CRF
20, raised until under 5 MB) and takes a poster. The recorder resets the demo between stories
itself (import story on held-back samples first, Plaid last) and confirms the AI's proposal only
in the co-op story. Flash messages are removed in the recording browser; the caption says what
happened instead. The videos show no errors or failed states (your call, 2026-12-04): waits are
cut, an awkward AI answer is retaken, and the Plaid story stops at the linked accounts instead of
forcing a "sign in again" reconnect.
Why: Playwright's own recorder takes the same frames but re-encodes them as 1 Mbit/s VP8 before
we see them, so small text loses detail; the screencast's JPEGs go to x264 once, and the stories
still come out well under 5 MB. Captions in the page stay in step with each action and need no
subtitle timing, and burned-in text plays the same everywhere. Cutting by segments keeps the
videos steady (no AI or Plaid spinner) without speeding anything up. Doing the resets in the
script makes a full run repeatable and always leaves the demo fresh with no bank linked.
Alternatives: Playwright's `record_video_dir` (tried first: simpler, softer text); ffmpeg-burned
subtitles (an .srt per story whose timings would drift with the AI's and Plaid's waits); one
continuous recording per story with the waits left in.

## 2026-12-04: Showcase page as plain static HTML and CSS (Milestone 15)
Decision: The showcase repository is one `index.html` and one `style.css` with no build step,
no JavaScript, no web fonts, no CDNs and no analytics: system fonts, light and dark through
`prefers-color-scheme`, the architecture diagram as inline SVG (a wide and a narrow drawing,
switched by CSS at 860px). Screenshots are re-encoded to 1600px WebP (about 1.5 MB for 18
files) and shown in a 16:10 crop from the top that links to the full image; where the app has a
dark capture, a `<picture>` source follows the reader's colour scheme. Story videos use
`controls preload="none" playsinline muted` with their poster; the hero loop autoplays muted,
and under `prefers-reduced-motion` CSS hides it and shows the poster instead. Media live in
`media/shots/` and `media/videos/`. The README repeats the page for GitHub with poster images
linking to the Pages site (GitHub doesn't play repo MP4s inline) and a text diagram. Every
number is counted from this repo on the day (pytest `--collect-only`, `apps/`, models, roadmap
ticks, `ai.kinds.KINDS`, the chat's read tools, `scanner.LABELS`, the cron registries).
Why: A page for employers should load fast, work everywhere and leak nothing to third parties;
with no scripts there's nothing to break or to keep updated, and Pages serves it as is.
2880px PNGs would make the site several times larger for no visible gain.
Alternatives: a static site generator or a CSS framework (a build step for one page); GIFs in
the README (large and low quality); a small script to pause the hero loop for reduced motion
(CSS alone covers it).

## 2026-12-12: "Not updating" counts from Plaid's last answer; demo tooling only on a local database (refines "Detecting Items Plaid isn't updating" and "Demo data through the import pipeline")
Decision: An Item's "last success more than 3 days old" is now measured from when Plaid last
answered `/item/get` (a new nullable `PlaidItem.update_status_checked_at`, migration 0009),
not from now; until Plaid has answered once, only a reported failure marks it. `seed_demo` and
`capture.py --prepare` refuse unless DEBUG is on, `VERCEL` is unset and the database is SQLite
or a Postgres on localhost.
Why: Both from the release review (2026-12-12), fixed at your request before deploying. Counting
from now made the banner tell users to check Plaid's Item Debugger when it was the app that had
stopped syncing (keys no longer valid, the cron failing), and a cron outage would have shown it
to everyone. DEBUG alone let a shell with DATABASE_URL pointing at Neon create the approved demo
user, whose password is in the repo, with the dev keys on it, in production.
Alternatives: comparing against `last_synced_at` (it also moves when `/item/get` fails, so stale
times would look overdue); a separate "sync isn't running" banner (not needed for the fix; Bank
connections already shows when each item last synced and whether its keys work); checking the
settings module name (a local shell can still point local settings at Neon).

## 2026-12-22: OpenCode Go, zero-retention models only (refines "Only LLM providers that don't train on prompts", "AI settings page and keys" and "Provider fallback on a daily limit")
Decision: Your ask ("Add opencode go"): OpenCode Go is a fourth provider (`opencode_go`), each
user's own key, through the OpenAI-compatible adapter at
`https://opencode.ai/inference/go/openai/v1` (OpenCode's Harnesses docs say every Go text model
is served on chat completions, translated where a model speaks another API). Offered, from the
0-day rows of OpenCode's Go page (read 2026-12-22): GLM-5.4 (large default), Kimi K3, Qwen4 Max,
MiniMax M4 (large), GLM-5.3 Flash (small default), MiniMax M3.1 Flash (small). Never offered:
models kept 30 days or more or used for training (Claude Haiku, GPT and Grok, Gemini, Muse
Ember, Beam Contributor, Iceman Contributor Free, SubQ Savant), DeepSeek (its zero-retention
agreement is renewed month to month), the "-fast" variants (not in the retention table) and
LongCat (needs a region setting in the workspace). Model IDs are the bare IDs from OpenCode's
docs and model lists (`opencode-go/` is only OpenCode's config prefix); not checked live (no key
here, and opencode.ai isn't reachable from the build session), so run `check_ai_models` once a
key is saved. Keys are checked on `/inference/go/v1/models`; 401 (unknown key) and 403 (no Go
subscription) are refused. Calls send User-Agent `copia/1.0` (OpenCode asks clients to name
themselves) and `x-opencode-session` (Go requires one): a UUID5 of the key's row ID and the
task, stable for its prompt cache and saying nothing about the user. No reasoning effort is
sent. Go is paid, so like Anthropic it's never a fallback and never falls back. Its docs name
no rate-limit headers (only a usage endpoint with 5-hour, weekly and monthly meters), so pacing
uses whatever generic headers come back and a bare 429 is the usual backoff then "try later".
OpenCode as the middleman: its privacy policy (effective 2026-12-01) says prompts "are passed
through to the upstream model provider to provide the services and are not stored", and its
Console models page says "Our providers follow a zero-retention policy and do not use your data
for model training", with the exceptions this decision leaves out. Neither page says in so many
words that OpenCode itself never trains on Go prompts; re-check when its terms change. A Go 403
counts as a refused key (the key is marked invalid) only when its body says the key or the
subscription is the problem (EntitlementError, authentication); a 403 that names a limit is a
rate limit, and any other 403 is a provider error, since Go also uses 403 for model access and
content policy.
Why: You have a Go subscription with higher limits and faster answers than the free tiers.
Limiting it to 0-day models keeps "never a provider or tier that can train on prompts".
Alternatives: offering every Go model (some train on prompts or keep them 30-55 days);
including DeepSeek (its agreement could lapse without the app noticing); making Go a fallback
(would start paid usage silently); reading Go's usage endpoint before each call (an extra
request per call; can come later if 429s turn out common).

## 2026-12-22: Connect your AI: one dropdown instead of a card per provider (refines "AI settings page and keys")
Decision: Your ask ("select connect your AI and then you can chose from a drop down"): AI
settings lists only the providers you have a key for (Replace, Delete) and has one "Connect
your AI" button. Its page has a provider dropdown (only providers without a key yet; "free,
recommended", "free", "paid", "subscription"), the key, and Cloudflare's account ID, shown only
for Cloudflare (a small Alpine component; without JS it shows with "Cloudflare only") and
required there. The picked provider's setup guide shows beside it. `/ai/keys/new/<provider>/`
still works and opens the page with that provider picked. Replace keeps its own page.
Why: Four providers made four boxes; most people connect one.
Alternatives: a dropdown on the settings page itself (the key and guide would crowd it); keeping
a card per provider with the guide folded away.

## 2026-12-24: Statements find their own account (Milestone 17; refines "CIBC and Wealthsimple parsers, multi-file review")
Decision: A dropped file is read twice: `/imports/new/check/` says what it is and saves nothing,
then the upload sends it again. The account is matched by rules in this order: the last 4 digits,
at least two transactions already there, where earlier files like it went, the only account it
fits. Two equally likely accounts means it asks. OFX (QFX, QBO) is read by our own tag scanner,
not an XML parser or a library. An unknown CSV shows guessed columns with the user's own rows to
confirm, and says when the running balance proves them. The last 4 digits are saved on an account
that has none once the user pairs a file with it (never the full number).
Why: With Plaid failing at BMO, importing is a weekly chore; picking the bank, layout and account
per file was most of it. OFX is one format for every bank and carries the closing balance.
Alternatives: asking the AI to read unknown layouts (against "never send statement files to the
LLM"); the ofxparse library (unmaintained, needs BeautifulSoup and lxml); keeping the first read
on the server between requests (a copy of a statement at rest).

## 2026-12-24: A statement's closing balance is saved as the user's own (Milestone 17; settles ISSUE-9's second point)
Decision: The review offers the closing balance the file states, or one counted forward from the
last known balance and what moved since, ticked unless the day already has another. Confirmed, it's
a `MANUAL` snapshot, so Plaid's same-day or older balance never replaces it; undo deletes it only
if this import added it. Investment accounts are left out (a statement's balance there is cash).
Why: Net worth stayed at Plaid's last balance however many statements came in. Bank data the user
confirmed beats a cached one.
Alternatives: saving it without asking (a card's sign differs between banks); a third source value
(everything that protects manual balances would have to learn it).

## 2026-12-24: The "not updating" banner is one line, and not everywhere (refines "Detecting Items Plaid isn't updating")
Decision: The banner says the bank, since when, and links to Import; the explanation and Item
Debugger link fold under "Why?". Home says it under Needs you instead, and the import pages show
the catch-up list: the exact dates per account, starting 3 days early, with steps for BMO, CIBC and
Tangerine from their own help pages.
Why: An outage at the bank lasts weeks. What helps by then is what to download, not why.
Alternatives: dismissing the banner (it would hide that numbers are old).

## 2026-12-24: Home answers "how am I doing" (refines "Home details: "Needs you" replaces the notices")
Decision: Home opens with one sentence worked out in Python (`insights/today.py`), then an ask box
(AI on), the key numbers, Needs you, coming up in the next days, insight cards, the latest
transactions, and the spending donut whose table is its legend.
Why: Four numbers with no comparison took work to read, and the latest purchases, the thing most
often checked, needed another page.
Alternatives: an AI-written daily brief (costs tokens on every visit, can't be checked, and is
missing with AI off).

## 2026-12-24: One press asks (refines "Assistant panel details")
Decision: `{% ask %}` and `{% ask_about %}` buttons on six pages, insight cards, over-budget rows
and the recap open the panel and send their fixed question at once. An empty panel's starters still
only fill the box. Under an answer, up to three fixed follow-ups by the tools it used. Questions
hold at most a category's name.
Why: A button that says exactly what it asks has nothing left to confirm; a starter is a beginning
to edit. Fixed text costs no tokens and can't suggest something the tools can't answer. "Per-page
starters (too many to keep good)" was turned down before: this is a small set, tested against the
toolsets.
Alternatives: model-written follow-ups (tokens on every answer).

## 2026-12-24: Ctrl K palette of plain links (Milestone 17)
Decision: A `<dialog>` on every signed-in page lists pages and actions from `navigation.commands()`
as ordinary links, filtered in the browser; typed text can also search transactions or be asked.
Why: More than 30 pages in five sections. Links need no new endpoint and stay reachable by keyboard
and screen reader.
Alternatives: a server search endpoint (a request per key press); a JS palette library (no build
step here).

## 2026-12-24: `add_transaction` never writes to a Plaid-linked account (Milestone 17)
Decision: The assistant can propose a transaction (cash lunch, money from a friend) into a manual
account: the one named, else the one hand-added transactions last went to. It refuses Plaid-linked
and investment accounts. The account's name shows on the card; the model gets its type.
Why: Typing a purchase is what the chat is quickest at. In a synced account the same purchase would
arrive again.
Alternatives: any account, relying on duplicate matching (hand-typed names rarely match the bank's).

## 2026-12-24: Transactions search by fixed rules (Milestone 17)
Decision: One box reads amounts, days, kinds, "uncategorized" and names
(`transactions/search.py`), and shows what it understood as chips that can be removed. Every other
word must be in the merchant's, category's or account's name (account names are encrypted, so they're
matched in Python). Quoted text is a merchant only; the app's own links quote (`search.exactly`).
When nothing matches it offers the question to the assistant.
Why: Instant, free, the same answer every time, and works with AI off.
Alternatives: the AI turning text into filters (a second or more and tokens per search);
Postgres full-text search (SQLite locally; amounts and dates still need reading).

## 2026-12-24: Tables become lists on phones (Milestone 17; refines "Visual refresh details")
Decision: Under 700px a script gives each cell of a table with 4 to 6 columns its column's heading
and CSS lays rows out as blocks. Tables of months (7 columns or more) keep scrolling sideways with
the first column held. Transactions, imports and Home use `.ledger`, whose rows are laid out for
phones by hand. Amounts never break across lines.
Why: 12 pages ran wider than a phone, with amounts cut off. One script fixes every table, also
future ones, without touching their templates.
Alternatives: `data-label` in every template (about 70 tables, easy to forget); hiding columns.

## 2026-12-24: Installable, with no service worker (Milestone 17)
Decision: A public manifest (`/manifest.webmanifest`), icons and theme colours make Add to Home
Screen install Copia. No service worker, no offline copy.
Why: Pages are `no-store` so money never stays on a device (hardening pass); a cache would undo
that. Browsers no longer need a worker to install.
Alternatives: an offline shell (nothing useful to show without data).

## 2026-12-24: Sync bookkeeping stays out of the change log (Milestone 17; ISSUE-7)
Decision: A model can list `UNAUDITED_FIELDS`; `core.services.update` saves them but records an
event only when something else changed too. `PlaidItem` lists its cursors and check times.
Why: The change log is for what changed in your finances. Nothing else gets this exemption without
a reason next to the list.
Alternatives: saving those fields past the services (breaks "all writes go through services").

## 2026-12-24: A weak statement match asks, and nothing sticks before confirming (Milestone 17; refines "Statements find their own account")
Decision: The matching order stays, but a match is only "sure" when it can't as well be another
account: "your last file like this went here" asks to check when more than one account fits, and so
does a number that matches an account of another type. The number is compared before the type. A
file's last 4 digits are saved on the account when the import is confirmed, not when it's uploaded,
and undo takes them back; until then they're on the batch (encrypted, nullable because an encrypted
column can't have a database default). You approved this before the v1.5 deploy.
Why: The release review showed a discarded or mistyped pairing teaching the app the wrong account,
which it then called certain. A wrong account costs far more than one extra look.
Alternatives: always asking (the weekly chore again); telling the digits from a discarded file apart
by the change log (fragile).

## 2026-12-24: The best model your key offers, for every task (Milestone 18; replaces "AI model routing per task", refines "AI settings page and keys")
Decision: Every task runs on the best model of the key in use. `routing.MODELS` ranks each
provider's models, best first; the list a provider returns when a key is checked is kept on the key
(`LLMCredential.offered_models`, the app's own models only), so a model the key can't use is never
the default. Picks per task moved to an Advanced page and win until cleared. Unchanged: with Groq in
use and a Cloudflare key saved, the chat goes to Cloudflare first (same weights, no minute limit),
and each takes over when the other's day runs out. AI settings lists saved keys with "Switch to ...";
adding a key offers "Connect and use it". A first key from any provider can turn the AI on.
Why: You asked for the best model unless you say otherwise, and an easy switch. The small model saved
tokens on quick jobs, at the cost of worse categories; one press on Advanced brings that back.
Not checked: the order of OpenCode Go's models (GLM-5.4 first) comes from our earlier default, since
its site and benchmark sites can't be reached from here. Anthropic's list stays at the 5.5 models:
the newer ones keep prompts for 30 days.
Alternatives: a small model for quick jobs by default (the old rule); asking the provider for its
best model (none says).

## 2026-12-24: The assistant helps with the app itself (Milestone 18; refines "Read-only chat")
Decision: `ai/apphelp.py` holds 13 topics of fixed text with app-built links. A short, plain question
about the app is answered from it in Python, with no AI call, marked "Copia" rather than "AI", and
saved in the chat; anything with an amount, a money word, two topics or more than 24 words goes to the
AI, which has the same text through a core tool, `get_app_help`. The text says nothing about the user;
the buttons, which do (which keys are saved), are kept with the answer and never sent. A question
holding something that looks like a key is refused before anything else, and isn't logged, saved or
shown again.
Why: "Add opencode go key" has one right answer, which should be instant, free and the same every
time, also when the key in use is the thing that's broken. A test reads the pages for the button names
the text quotes, so a rename can't leave it wrong.
Alternatives: only a tool (a call, and small models take the request for an expense); a propose tool
that saves keys (keys never go through a model, and proposals may never write AI settings).

## 2026-12-24: Transfers between your own accounts are found and asked about (Milestone 18; refines "Import intelligence", "Transactions sync" and "AI suggestions")
Decision: `transactions/transfers.py` pairs opposite amounts in the same currency, in two of your
accounts, within 5 days, when both name the same person, both read as money moved, or they share a day
and neither says otherwise; ties are left alone, as are rows you categorized. Pairs are asked about,
not linked: one page marks them all, and "Not a transfer" is remembered (`TransferDismissal`). They
link by themselves only when both halves are already transfers, or you've marked the same two sides
before and haven't said no since. A row in a pair isn't sent to the AI, and the AI's income categories
are never offered for a bare e-transfer.
Why: -500 and +500 on one day is nearly always you, but a friend paying you back looks the same, and a
wrong link hides real income. After one yes the rest needs no asking.
Alternatives: linking every same-day pair (silent mistakes in your totals); letting the AI decide (it
isn't told which account a row is in).

## 2026-12-24: The user's words for an account are matched in Python (Milestone 18; refines "AI data rules wording")
Decision: A tool may take an account as the user said it ("BMO", "my savings");
`banking/lookup.py` matches it to their accounts by bank, name or type, never by digits.
`find_transactions` and `set_own_account_matches` use it. Results and errors never name an account to
the AI, only to the user on the card. The propose tool's name avoids "transfer", which the
never-available guard keeps for tools that would move money; it only labels rows.
Why: The rule that account names never reach the AI stays as it is, and the question works anyway: the
AI hands back a word the user typed.
Alternatives: sending names or nicknames to the AI (breaks an approved rule); refs per account (the AI
can't tell which is BMO).

## 2026-12-24: The last step of a chat turn is for the answer (Milestone 18; refines "Read-only chat")
Decision: Still at most 5 model calls a turn. The results before the fifth tell the model to answer
now with what it has. If it still doesn't, proposals it made are kept and shown with a line from the
app; with none, the message says it took too many steps and to ask for one part at a time, and only a
real lack of time is called that.
Why: The work was done and thrown away, and the message sent you looking for the wrong cause.
Alternatives: more steps (slower, and a model that searches without a way to finish uses those too).

## 2026-12-25: Averages count only what the transactions cover, totals count refunds (Milestone 19; refines "Runway: cash less credit cards, trailing average, planned income on top", "Charts dashboard details" and "Proactive insights and weekly check-ins")
Decision: Every average and month-on-month comparison uses runway's rule (`transactions/coverage.py`): a
month counts when the transactions start by its 7th, a week by its 3rd day. The month-end projection
waits for 28 days of transactions. A month that isn't covered gets no savings rate, and its summary
names the days it covers. A month's total counts a category with more refunds than spending; the donut
still leaves it out, and its table lists it. One-offs are judged from charges up to today.
Bills' headline includes bills that start later, and a summary line about a charge you haven't confirmed
says it's a guess.
Why: Three days of November counted as a month made every figure after it look high, on the first day
someone uses the app. The thresholds and the detection rules themselves haven't changed.
Alternatives: hiding insights for the first month (nothing to look at); scaling a part month up (one
rent payment becomes ten).

## 2026-12-25: A budget and a goal count what's there now (Milestone 19; refines "Rollover and safe to spend" and "Sinking funds")
Decision: A budget's row counts what it carried in, so "left" is the same on Budgets, Home and in the
chat; a row converted to another period doesn't, since the carry belongs to the budget's own. The AI gets
the amount you set, with the carry beside it, so it never calls the sum your budget. A fund
that holds less than it did at the month's start asks for the amount that still reaches its target.
Why: Two pages gave two answers for the same budget, and a fund you'd taken money out of kept asking for
too little to get there.
Alternatives: showing the carry as a separate line everywhere (still two numbers to add up).

## 2026-12-25: A form is sent once, and what you typed survives (Milestone 19; refines "Auth details")
Decision: `static/js/forms.js` sends a form once per press and keeps it on the page when there's no
connection. On a touch screen, a form with typed text first waits for one tiny request to be answered (4
seconds, 15 after a miss), since a phone often shows a signal that lets nothing through.
A browser without `AbortSignal.timeout` or `requestSubmit` (iOS 15, Chrome 102 and older) sends every
form the ordinary way. `SentTwiceMiddleware` answers an identical form from the same page by going where
the first one went; the session keeps hashes of the last 20, never the content. Two copies can arrive at
once, so it claims the form in the cache first (a keyed hash of session and form) and lets go unless it
was done. A second copy waits a second, then goes where the first went, runs itself if that was let go,
or says it's still being saved. A claim lasts 60 seconds, and where it went 5 minutes. An edit saved over someone's
newer one (another tab) merges by field, and asks when both changed the same field. A form whose picks
are the work, like an import review, is held the same way (`data-keep-picks`).
`SignInRequiredMiddleware`, a subclass of Django's, brings you back to the page your form was on after
signing in, and says why. Two separate forms with the same content are two purchases.
Why: Pressing Save twice on a slow connection added the purchase twice, and on a dropped one it looked
saved when it wasn't.
Alternatives: refusing a purchase that looks like the last one (two coffees are real); keeping typed text
on the device (breaks the no on-device copies rule).

## 2026-12-25: The app writes names into the AI's answers, and Python writes the sentence (Milestone 19; refines "AI data rules wording" and "The user's words for an account are matched in Python")
Decision: The AI gets a stand-in for a goal, fund, account, term, bill or pay ("{goal-kqmzrtwp}") and the
app puts the name in when it shows the answer (`refs.with_names`). Tools that answer a common question
return a finished `answer` in words (runway, safe to spend, spending) for the AI to pass on.
Why: "Your goal goal-kqmzrtwp" made no sense to read. All six models tried on the same questions got a
different part of a ranking or a date wrong when they put it into words themselves.
Alternatives: sending names (breaks an approved rule); more prompt rules (every call pays for them, and
models still slipped).

## 2026-12-25: Proposal cards: short, corrected in place, and remembered (Milestone 19; refines "AI proposals" and "Transfers between your own accounts are found and asked about")
Decision: A card shows what changes, one number and Confirm, with the rest folded. A later proposal about
the same thing closes the earlier one ("no, 16"), and Keep both opens it again. For a purchase, the same
thing is the same amount or the same place, proposed the same day; only the likeliest card closes, never
one you chose to keep, and the new card says which. A later change to something saved replaces the
earlier one only when both change the same field from the same date, or when only the date is corrected
or left out: a raise from January and another from July are two cards, confirmed in either order. Keep
both starts the seven days of both cards again. The propose tool's result says which waiting card the new one
replaces, or that a kept one waits too, from the same matching that does it, so the answer and the cards agree.
A draft remembers which cards the model was told about: when saving does something else (you confirmed the old
one meanwhile, say), the new card says what's true now, in Python, next to Confirm, and when a waiting turn
drops a draft the answer says so. The prompt says what became of each proposal in the
chat, never with a name. Cash never comes out of a card, a line of credit or a loan: a cash purchase with
nowhere to go is one card that adds a Cash account too, and one that lands in chequing says why. Transfers you ask for by account, amount or day are offered even
when you had categorized a row yourself; "mark my transfers" and the ones Copia finds by itself leave
those alone.
Why: A correction left two cards, and confirming both recorded lunch twice. After Confirm, the assistant
kept asking you to confirm.
Alternatives: a time limit instead of matching the thing (would close a real second purchase as well);
letting the model edit an earlier card (it can't see which one you mean).
Catch: two real purchases at one shop on one day need Keep both, and correcting two things at once (the
amount and the place, or the amount and the date) leaves two cards.

## 2026-12-25: 6,000 output tokens for models that think, and a cut-off answer says so (Milestone 19; refines "LLM gateway")
Decision: The chat and the check-ins may use 6,000 output tokens (4,000 on Cloudflare, 1,200 on Groq);
quick tasks 4,000 (2,000 on Groq). An answer cut off for length is asked for once more, shorter, and
if that's cut off too it's shown with a line saying so. A category answer that's cut off is asked for again
with half the rows; one row alone that's cut off is given up and the run stops.
Why: The thinking counts toward the limit, so some answers stopped mid-sentence or came back empty.
Alternatives: turning thinking off (not every provider allows it, and answers got worse).

## 2026-12-25: AI trouble is said before you type, with its fix (Milestone 19; refines "AI settings page and keys")
Decision: `ai/health.py` says on every page with a question box when a key was refused or the month's
limit is used up, with a button to replace the key or raise the limit, and gives a note from 80%. The
limit is also shown as about how many questions it buys. The default limit is still 1,000,000 tokens.
Why: You found out only after writing the question, and "tokens" says nothing about how many are left.
Alternatives: raising the default as well (your money, so it's your call; asked, see the roadmap).

## 2026-12-25: Imports write in bulk, and an unwanted import leaves nothing (Milestone 19; refines "Import intelligence" and "Statements find their own account")
Decision: Confirm and undo use `core.services.create_many` and `delete_many`, which still validate every
row and write one audit event each, but send no `post_save` (`transactions_added` tells the budgets).
An account that an upload opened goes when its file is discarded or undone and nothing else is in it
(`ImportBatch.opened_account`). A file already imported into another account starts unticked. A category
you pick in the review spreads to that merchant's untouched rows, except e-transfers and matched
transfers. An import that only replaced a balance offers "Change the balance" instead of Undo, since the
old amount isn't kept. A file already in another account starts with its balance unticked too, and left
untouched it changes nothing here. A pasted statement can have no header row (`parsers/pasted.py`). For
pasted text, not files, a saved column mapping (2026-10-23) only fills in the answers: the examples and the
swap button always show. Signs come from CR and DR marks, else from a running balance that adds up, else
from the saved mapping, else a guess. A line that starts with a date and can't be read refuses the paste
and is quoted.
Why: 2,000 rows took 30,685 queries and could run past Vercel's limit; now 526, and 58 to undo.
Alternatives: importing in several requests (half an import if one fails).
Catch: a pasted card page that shows a running amount owed reads backwards until you press the swap button.

## 2026-12-25: Sign-up does the same work for an email that already has an account (Milestone 19; refines "Approved sign-up")
Decision: Sign-up hashes the password for a taken email too, and a new account's default categories are
saved in one go. The page, the redirect and the emails were already the same.
Why: 13 ms against 374 ms told anyone with a stopwatch who has an account. Now 201 ms and 212 ms here
(not measured on Vercel).
Alternatives: a fixed delay (slows everyone, and still leaks when the server is busy).

## 2026-12-25: On a phone, Back closes what covers the page (Milestone 19; refines "Assistant panel details" and "Visual refresh details")
Decision: Under 900px the assistant and the search add one step to the browser's history (`back.js`), so
Back closes them. htmx keeps no page copies on the device. The question box is one growing line, with
its notes folded. Buttons, links and rows are pressable past what's drawn, on touch screens only.
Why: Back left the page with the question in it. The box and its notes took two thirds of the screen.
htmx's own copies went against "no on-device copies of pages".
Alternatives: the assistant as a page of its own on phones (loses the page you're asking about).

## 2026-12-25: One way to write dates and money (Milestone 19)
Decision: "Dec 24, 2026" everywhere ("Dec 24" when the year is plain), from `config/formats/en_CA/` and
`core/dates.py`. Canadian amounts carry no code; other currencies do. A typed date can be at most a year
ahead or 50 back, and a balance can't be dated after today.
Why: Four date styles on one page, and "$200.00 CAD" beside "$200.00". "2062" for "2026" was saved.
Alternatives: ISO dates (exact, but not how anyone reads a statement).

## 2026-12-25: UX problems found by testers are kept as tickets in `.swarm/` (Milestone 19; refines "Issues log in docs/issues.md")
Decision: Your swarm brief: tickets in `.swarm/issues/`, the bar they're held to in `.swarm/RUBRIC.md`,
how the workers share the repo in `.swarm/WORKERS.md`. docs/issues.md keeps what you or a friend report,
plus one entry that sums up a round.
Why: 100-odd tickets with steps and screenshots would bury the few issues that need you.
Alternatives: GitHub issues (public if the repository ever is).

## 2026-12-25: Your five answers to the testers' questions (Milestone 19; changes part of "Proactive insights and weekly check-ins", "Remaining graphs on a Trends page" and "Monthly summaries"; refines "Sinking funds", "Goal planning" and "LLM gateway")
Decision: (1) Nothing says or colours "over plan", the AI included, until budgets and planned bills cover at
least half of the month's spending; until then Home and Trends say how much is covered, with Add budgets.
(2) A first month whose transactions start after the 7th gets no monthly summary; those already written
stay. (3) A goal or fund that starts after the 1st asks that month for its days left out of its days, and
the later months make up the rest, the last one taking the rounding. Money added on the first day counts
toward that share. (4) "Cash" is a choice when adding a purchase. The account is made with the first
purchase, never alone, by the same code as the assistant's card (`banking/cash.py`). (5) The AI limit starts
at 3,000,000 tokens a month. People who already had a limit keep it, except a staff member's untouched
1,000,000 (migration ai 0015).
Why: You said yes to each. One dining budget made a new person "$1,219.10 over plan"; the first thing the app
wrote was a summary of three days; a goal added on Dec 24 dropped safe to spend to $0.00; cash had nowhere to
go; and the old limit lasted about 80 questions.
Alternatives: raising everyone's limit (it's their key and their money); taking goals off what the plan
leaves over first (hides that saving costs something today).
Catch: "Per week" still counts a goal's first week whole, and a repeating fund's later rounds have no
such share.
