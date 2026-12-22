# Issues

<!-- Problems users report or hit: bugs, outages at a provider, confusing behaviour,
     setup trouble. Log each one when it comes up, even if it's fixed the same day, so
     we can look it up later. Keep entries short. Number issues in order and never
     reuse a number. When one is resolved, update its Status and Resolution lines and
     move it to Resolved; never delete an entry.

Entry format:

### ISSUE-N: short title
Reported: YYYY-MM-DD, by whom (you, a friend, a test user).
Status: open | waiting on <someone or something> | resolved YYYY-MM-DD
Area: the app area or provider (Plaid, imports, AI, sign-up...).
Symptom: what the user saw.
Cause: what's actually wrong, or "unknown" with what was checked.
Workaround: what the user can do meanwhile.
Fix: the roadmap task, decision or PR that fixes it, or "none needed / external".
Resolution: (when resolved) what fixed it and how it was checked.
-->

## Open

### ISSUE-1: BMO accounts stopped updating from Plaid
Reported: 2026-12-01, by you.
Status: waiting on Plaid and BMO
Area: Plaid (BMO Bank of Montreal)
Symptom: after syncing, BMO transactions and balances are 1 to 2 months old. Update 2026-12-12:
the BMO balance history in production changed once, between 6 and 7 December (19,724.64 to
17,071.99 CAD), then showed 17,071.99 every day through 12 December although you kept
spending. So Plaid got through to BMO about once and is failing again; production (still v1.2)
also logs Plaid's unchanged cached balance as a new row each day, which is ISSUE-2, fixed on
main but not deployed yet.
Cause: external. Plaid's Item Debugger shows the BMO Item failing: last successful Transactions
update 2026-11-02, last failed update 2026-12-01. Across Plaid, BMO Transactions updates
succeed 33% of the time and new BMO links 58%, and Plaid's banner says new BMO connections hit
INTERNAL_SERVER_ERROR. Nothing in our setup causes it.
Workaround: follow the issue in Plaid's dashboard. Try Reconnect once if Bank connections offers
it (it keeps the same Item). Don't disconnect and relink: new BMO links are the ones failing,
and a relink uses another of the Trial plan's 10 Items. Meanwhile, import BMO statements into
the same Plaid-linked accounts; when Plaid catches up, sync merges each Plaid row into its
matching imported row (decision "Plaid vs imported duplicates and merging accounts"). Afterwards,
check November for doubles: ties and very different merchant names are kept as two rows.
Fix: external. ISSUE-2 covers the app's side (the stale balance shown as current). Since
Milestone 14 task 1 (2026-12-02) the app warns on every page while Plaid isn't updating an Item,
with links to the Item Debugger and this workaround. Since task 2 (2026-12-02) that banner
also says when Plaid reports the bank's transaction updates failing for everyone (decision
"Bank-wide outages from Plaid's institution status").

### ISSUE-3: A friend's Plaid account only has Sandbox keys
Reported: 2026-12-01, by you.
Status: waiting on Plaid (Trial plan review, 2 to 3 business days)
Area: Plaid setup
Symptom: a new individual Plaid account showed only Sandbox keys; "Get access" beside the
Production keys reopened an already submitted form.
Cause: the free Trial plan needs Plaid's review before the Production secret appears. The
dashboard showed "Free Trial, we'll review your request in 2-3 business days". The setup guide
also sent users to the paid Production request instead of the Trial plan form. Signing up with
Google sends no verification email; that's expected and not the cause.
Workaround: wait for the review. Joining your Plaid team would work but shares your 10 Items and
lets each of you see the other's Plaid activity.
Fix: setup guide corrected in adamcraigprice/budgeting-app#127 (Trial plan form, the review
wait, what to enter). Close this once the friend has Production keys connected.

### ISSUE-5: A Wealthsimple PDF that mentions BMO is read as a BMO statement
Reported: 2026-12-04, by Claude (building the demo data).
Status: open
Area: imports (PDF statements)
Symptom: a Wealthsimple Cash PDF with a row like "Transfer in from BMO" is saved with parser
bmo_pdf, so the review would warn that the file's bank isn't the account's institution.
Cause: `parsers/pdf.py` takes the first bank in `BANKS` whose name appears anywhere on page 1,
and BMO is checked first; a transaction description counts as much as the letterhead.
Workaround: none needed to import: the rows read correctly and only the bank label and warning
are wrong. The demo's statements say "Transfer in from chequing".
Fix: none yet. Likely: prefer the bank named in the lines above the table header, or the one
named most often.

### ISSUE-6: Plaid Link's page logs a CSP violation for an inline style
Reported: 2026-12-04, by Claude (capturing the showcase screenshots).
Status: open
Area: Plaid (Link page), CSP
Symptom: opening Plaid Link logs "Applying inline style violates the following Content Security
Policy directive 'style-src 'self''" in the browser console. Link opens, links and returns as
usual.
Cause: Plaid's `link-initialize.js` sets a style attribute on the page; our CSP allows styles
from our own files only (`views.link_csp` adds only Plaid's script and frame).
Workaround: none needed: nothing visible breaks.
Fix: none yet. Allowing it means loosening `style-src` on the Link page, which needs your
approval; leaving it as is costs only the console line.

### ISSUE-7: Every Plaid sync writes an audit event per bank connection
Reported: 2026-12-12, by Claude (release review).
Status: open
Area: Plaid sync, change log
Symptom: expected, not yet seen: the change log fills with automatic "Changed Plaid item" rows.
Cause: `sync._sync_balances` saves `/item/get`'s update times through `services.update`, which
audits any changed field, and those times change on almost every sync.
Workaround: none needed; filter the change log by "You" or "AI".
Fix: none yet. Leave the update-status fields out of the audit diff, or save them without an
audit event.

### ISSUE-8: Unexpected Plaid data stops a whole cron run
Reported: 2026-12-12, by Claude (release review).
Status: open
Area: Plaid sync, daily cron
Symptom: not seen yet. A malformed timestamp from `/item/get` or a validation error while
saving a bank's status would stop that cron run instead of skipping one bank connection.
Cause: the new Plaid calls only catch `Unreachable` and `PlaidError`; `sync_stale` has no
per-item guard (the same was already true of `/accounts/get`).
Workaround: none needed; the next cron run or Sync now retries.
Fix: none yet. Catch ValueError and ValidationError in `_update_status_fields` and
`_check_institution`, or guard each item in the cron loop.

### ISSUE-9: Small edge cases from the release review
Reported: 2026-12-12, by Claude (release review).
Status: open
Area: sign-in, Plaid balances, sign-up approval
Symptom: none seen. (1) A double-pressed Sign in can show "pressed more than once" after the
first press already signed in. (2) A Plaid balance replaces a same-day balance saved by a
statement import (only hand-entered ones are protected). (3) Approving an account clears its
lockout by the email as stored, while axes keys lockouts by the lowercased address.
Cause: as above; (3) has no effect while sign-up lowercases emails.
Workaround: none needed.
Fix: none yet. (1) skip the guard for a signed-in request; (2) decide whether imports get the
same protection; (3) lowercase the email in `reset_lockouts`.

## Resolved

### ISSUE-10: Two sinking-fund AI tests fail now that their goal date has passed
Reported: 2026-12-22, by Claude (test run during the OpenCode Go task).
Status: resolved 2026-12-22
Area: AI proposals, sinking funds (tests only)
Symptom: `test_funds_have_refs_in_get_goals_and_funds` and
`test_add_fund_proposes_a_repeating_sinking_fund` in `apps/ai/tests/test_money_side_proposals.py`
failed (`DivisionByZero` in `budgets/funds.py` `_status`, and "The date it's needed by can't be
before saving starts"), on main too.
Cause: the tests' goal date is 2026-12-15 and their `today` fixture patches
`timezone.localdate`, but `SinkingFund.start_date`'s default named `timezone.localdate` itself
(bound at import), so new funds started on the real date, after the goal. Not a user-facing bug:
the form and proposal validation refuse a goal date before "Saving from".
Workaround: none needed.
Fix: the default is now `budgets.models.today()`, which looks the date up on each call
(migration budgets 0005, default only); a first fixture-only fix depended on test order
(Django caches a field's default). OpenCode Go PR, #140.
Resolution: both tests pass; full suite green.


### ISSUE-4: "Your savings rate went up" for a month that saved nothing
Reported: 2026-12-04, by Claude (seen on the demo user's Home page).
Status: resolved 2026-12-04
Area: insights (good-news cards)
Symptom: Home said "You saved -111.3% of your income in November, up from -212.3% in October."
Cause: `good_news_cards` only checked that the rate rose by a point, not that the month saved
anything.
Workaround: dismiss the card.
Fix: Milestone 15 task 1 (seed_demo), PR for "Demo data".
Resolution: the card now needs last month's rate above 0; a test covers two months of spending
more than came in. Checked on the demo user's Home page.

### ISSUE-2: Stale Plaid balances are recorded as today's balance
Reported: 2026-12-01, by you (found while looking into ISSUE-1).
Status: resolved 2026-12-02
Area: Plaid sync, balances
Symptom: an account's balance history shows the same amount every day (19,724.64 CAD from
14 Nov to 1 Dec), although the real balance changed.
Cause: `apps/plaid_sync/balances.py` saves `/accounts/get`'s balance under today's date on
every sync. That endpoint returns Plaid's cached balance as of the Item's last successful
update, which for a failing Item can be weeks old. Plaid's logs show every call for the failing
BMO Item (`/accounts/get`, `/transactions/sync`) answering 200 OK with no error: Plaid reports a
failing Item only through `/item/get`'s `status.transactions.last_successful_update` and
`last_failed_update` (the same dates the Item Debugger shows) and bank-wide health through
`/institutions/get_by_id` with `include_status`. The app calls neither, so it can't warn the
user, and a balance typed in by hand for today is overwritten by the next sync.
Workaround: check the bank in Plaid's Item Debugger (the setup guide's new "If a bank's data
looks out of date" section explains it); net worth for the affected accounts is wrong until
Plaid recovers.
Fix: roadmap Milestone 14, "Plaid data freshness". Task 1 (2026-12-02) saves /item/get's
last successful and failed updates on each sync and warns on every page while an Item isn't
updating; task 2 (2026-12-02) adds Plaid's bank-wide status to that warning; task 3
(2026-12-02) dates the balance (decision "Plaid balances dated by Plaid's last update").
Resolution: `/accounts/get` balances are now saved under the local date of Plaid's last
successful update, not today's: a failing Item keeps rewriting the snapshot for that old date,
a balance older than the account's newest snapshot is skipped, and a hand-entered balance is
never replaced by a Plaid one from before it was entered. Checked with tests that sync a
failing Item (apps/plaid_sync/tests/test_stale_balances.py). Rows already saved as today's
before the fix (14 Nov to 1 Dec for the BMO account) stay; they can be corrected or deleted on
the account's balance history.
