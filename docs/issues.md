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
Symptom: after syncing, BMO transactions and balances are 1 to 2 months old.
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

## Resolved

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
