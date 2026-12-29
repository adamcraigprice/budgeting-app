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
Since Milestone 17 the Import page lists the exact dates to download for each BMO account, BMO's
Quicken file reads as it is, and the import updates the balance too.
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

### ISSUE-16: A card you've overpaid can be offered as money owed
Reported: 2026-12-24, by Claude (release review for v1.5).
Status: open
Area: imports (OFX closing balance)
Symptom: an OFX file from a card with a credit of $50 offers a closing balance of $50 owed.
Cause: banks differ on the sign of a card's balance in OFX, so `parsers/ofx.py` takes its size.
Workaround: change the amount on the review before importing (it's shown there), or untick it.
Fix: none yet. A real file from your card's bank would show which sign it uses.

### ISSUE-23: What a card says about an earlier one is wrong or missing in rare cases
Reported: 2026-12-29, by Claude (release review for v1.6.2).
Status: open
Area: AI chat (proposal cards)
Symptom: all after you decided on a card while its correction was still being answered (ISSUE-22).
(1) A second correction ("no, 17") loses the "Already confirmed" warning, unless it's a purchase with the same
shop, day and account. (2) If you then delete the confirmed purchase, the card still says "you'd have both", and
that line can hide a true warning about another purchase. (3) The line stays after Tweak makes the card
something else. (4) Two tabs asking at once can leave a card without the warning. (5) "A change I was drafting
has no card" can show above that very card, or blame a deletion when the thing was already added.
(2), (3) and the first half of (5) are new in v1.6.2.
Cause: `replace_earlier` doesn't carry `differs` over; `_since_told` doesn't look at whether the confirmed row
still exists or follow `replaced_by`; `chat.LEFT_OUT` has one wording for every reason.
Workaround: before confirming, look for the same purchase in Transactions. Nothing is saved without Confirm.
Fix: none yet. (1) and (2) first: carry `differs` over, and say "you'd have both" only while the row exists.

### ISSUE-24: A refund on a used-up budget reads differently on Budgets
Reported: 2026-12-29, by Claude (release review for v1.6.2).
Status: open
Area: budgets, weekly check-ins
Symptom: a $20 weekly budget, $50 overspent before, and a $5 refund: Budgets and the assistant say "$5.00
left"; Home and the check-in say nothing is left. With a refund larger than what's missing, the check-in says
the whole refund is left. v1.6.1 does the same, apart from the check-in's "nothing left".
Cause: `BudgetRow.remaining` counts a net refund; `rollover.py` and Home count it as $0 spent.
Workaround: go by Home.
Fix: none yet. Decide whether a refund makes up for an earlier overspend, then use one rule everywhere.

## Resolved

### ISSUE-22: The assistant can say a card was replaced when it wasn't
Reported: 2026-12-28, by Claude (release review for v1.6.1).
Status: resolved 2026-12-28
Area: AI chat (proposal cards)
Symptom: you correct an amount and confirm the old card before the answer arrives, or the answer arrives
after midnight. The answer says the new card replaced the old one, but both count. The cards are right.
Cause: `proposals.about_earlier` tells the model before the answer; `replace_earlier` decides again on saving.
Workaround: trust the cards, not the sentence.
Fix: commit 1777fcf (`.swarm/issues/ISSUE-930.md`).
Resolution: the new card says what's true of the old one above Confirm, and that confirming both adds a
second one. A change dropped while a turn waited is said under the answer. Tried in Chromium at phone size
with fake answers: the old card confirmed, rejected and left alone while the answer was being written.

### ISSUE-21: A refund makes a used-up budget count as on track again
Reported: 2026-12-28, by Claude (release review for v1.6.1).
Status: resolved 2026-12-28
Area: weekly check-ins, monthly summaries
Symptom: a weekly budget an earlier overspend used up counts as "on track" when a refund came in that week.
Without a refund it's right (`.swarm/issues/ISSUE-927.md`).
Cause: `BudgetRow.used_up_before` (`apps/budgets/summary.py`) looks for spending of exactly zero, and a net
refund is below zero. `rollover.py` already treats a net refund as $0 spent.
Workaround: Home shows the right amount left (Budgets counts the refund: ISSUE-24).
Fix: commit 92e7503 (`.swarm/issues/ISSUE-929.md`).
Resolution: a net refund counts as nothing spent, unless it's more than what the overspend still takes. Tests for
the check-in, the AI's numbers and the monthly summary.

### ISSUE-20: What a round of testing like real people found
Reported: 2026-12-25, by Claude (the test loop you asked for).
Status: resolved 2026-12-25
Area: everywhere
Symptom: 146 problems, each with its steps in `.swarm/issues/`; 19 serious (S1). Among them: Save
pressed twice on a slow connection added a purchase twice; a category change on a bad connection looked
saved when it wasn't; a second tab quietly undid the first one's edit; a card payment marked as a transfer
left its other half as income; a goal's monthly amount wasn't enough to reach it; three days of data
counted as a month; and the assistant stopped mid-sentence, ranked stores wrong and refused your
e-transfer request when one side had been filed as pay.
Cause: mostly tests with a fast connection, full months of data and someone who knows the app.
Workaround: none needed.
Fix: Milestone 19 and the decisions dated 2026-12-25.
Resolution: all 146 fixed and tried again afterwards, the assistant's with a real model on 2026-12-28. 18 of
them came from the release review for v1.6 and 3 from that live check. Known limits: a connection that drops between the check and the save still loses the text; Safari and real phones weren't
tried; summaries already written keep their old wording.

### ISSUE-19: The chat gave up on "my e-transfers from BMO to CIBC"
Reported: 2026-12-24, by you (screenshot, after switching to the OpenCode Go key).
Status: resolved 2026-12-24
Area: AI chat
Symptom: a plain request to mark e-transfers between two of your accounts ended in "The AI couldn't
finish looking that up in time. Try a narrower question."
Cause: ours, not the key's or the model's. The AI is never told account names, so "BMO" and "CIBC"
meant nothing to it; its search didn't say which account a row was in or take one to look in; and no
tool marked two rows as one transfer. So it kept searching until its 5 steps were used, and a turn
that ran out of steps threw away what it had found and blamed time. (One message covered both steps
and time, and production's logs can't be read from here, so "steps" is read from the code.)
Workaround: open one of the two and press Mark as a transfer.
Fix: Milestone 18; decisions "The user's words for an account are matched in Python" and "The last
step of a chat turn is for the answer".
Resolution: the exact message is a test: two AI calls, one proposal naming the transfers, confirmed
with one press. Also an eval case (`own-transfers`), not yet run against a live model.

### ISSUE-18: Money moved between your own accounts was suggested as pay
Reported: 2026-12-24, by you (you declined the suggestions).
Status: resolved 2026-12-24
Area: AI suggestions, transfers
Symptom: an e-transfer you sent yourself was suggested as income where it arrived, and stayed as
spending where it left.
Cause: the app linked two halves only when one was already labelled a transfer or your bank said so.
A bare "E-transfer (received)" went to the AI, which saw money coming in and nothing else.
Workaround: Mark as a transfer, one at a time.
Fix: Milestone 18; decision "Transfers between your own accounts are found and asked about".
Resolution: tests with a -500 and a +500 on the same day in two accounts, and checked in the browser.
Pairs already in your data show on Home and in Transactions after the deploy.

### ISSUE-17: Couldn't find where to add or switch an AI key, and the assistant didn't know either
Reported: 2026-12-24, by you (screenshot: "add opencodego key" answered with questions about an
expense).
Status: resolved 2026-12-24
Area: AI settings, AI chat
Symptom: with a Groq key saved, adding an OpenCode Go key and switching to it was hard to find, and
the assistant took the request for a subscription.
Cause: the page led with provider details and hid adding behind one button; "default provider" was a
dropdown lower down; and the assistant had no information about the app, only about money. Also
found: a first key from any provider but Groq couldn't turn the AI on.
Workaround: AI settings, Connect your AI, then the default provider.
Fix: Milestone 18; decisions "The best model your key offers, for every task" and "The assistant
helps with the app itself".
Resolution: a button per provider, "Switch to ..." beside each saved key, "Connect and use it" on the
key form, the palette finds them by provider name, and your exact message now answers with an "Add an
OpenCode Go key" button. Checked in the browser on desktop and phone.

### ISSUE-15: A statement could go to the wrong account, or never finish reading
Reported: 2026-12-24, by Claude (release review for v1.5; never in production).
Status: resolved 2026-12-24
Area: imports
Symptom: two new accounts at one bank became one; a file discarded from the wrong account went back
there, marked certain; a chequing PDF that mentions savings went to savings; a PDF with a row of
asterisks could take minutes; an old month downloaded today hid the months after it.
Cause: new accounts compared by name and type only; the last 4 digits saved at upload; a PDF's type
guessed from words before its number was compared; patterns that tried every split of a long line;
coverage read the balance's date.
Workaround: none needed: fixed before the deploy.
Fix: decision "A weak statement match asks, and nothing sticks before confirming"; imports 0011.
Resolution: each has a test that failed before the fix (the new accounts were checked in the
browser: imports.js has no test runner). Lines of 20,000 characters now read in milliseconds.

### ISSUE-11: Importing a statement never updated the account's balance
Reported: 2026-12-24, by Claude (going through the app as you would use it).
Status: resolved 2026-12-24
Area: imports, net worth
Symptom: with BMO stuck in Plaid (ISSUE-1), importing its statements added the spending but net
worth and the account stayed at the old balance until you typed one in.
Cause: imports read transactions only; the files' closing and running balances were ignored.
Workaround: type the balance on the account's page.
Fix: Milestone 17, closing balances (`apps/imports/balances.py`).
Resolution: the review offers the file's closing balance, or one counted from the last known one;
confirmed in the browser and by tests, and undoing the import takes it back.

### ISSUE-12: The "not updating" banner filled the top of every page
Reported: 2026-12-24, by Claude (same review).
Status: resolved 2026-12-24
Area: layout, Plaid
Symptom: one stuck bank put a paragraph above every page for weeks, including pages where nothing
could be done about it.
Cause: the banner carried the whole explanation, on purpose, when the problem was new.
Workaround: none.
Fix: Milestone 17, catch-up. One line with a link to Import, the explanation under "Why?"; Home
says it under Needs you and the import pages list the dates.
Resolution: checked on desktop and phone widths; tests cover which pages show it.

### ISSUE-13: One test took 12 minutes
Reported: 2026-12-24, by Claude (running the suite).
Status: resolved 2026-12-24
Area: tests (AI toolsets)
Symptom: the full suite sat on `test_toolsets.py` for about 12 minutes.
Cause: a test over every combination of toolsets matched the same question's words again for each.
Workaround: none needed.
Fix: Milestone 17. The question is matched once; the same combinations are still checked.
Resolution: the file runs in seconds, the whole suite in under two minutes on four workers.

### ISSUE-14: A card payment with no matching account counted as income
Reported: 2026-12-24, by Claude (importing a card statement on its own).
Status: resolved 2026-12-24
Area: imports, categories
Symptom: "Payment Thank You/Paiement Merci" on a credit card statement came in as income when the
paying account's side wasn't imported, so the month looked richer than it was.
Cause: only a matched pair became a transfer; nothing recognised a payment by its name.
Workaround: pick the Transfer category for the row (it's remembered).
Fix: Milestone 17. A default rule files payment wording under Transfer, whichever way it goes.
Resolution: tests cover both sides; your own rules still win over it.

### ISSUE-9: Small edge cases from the release review
Reported: 2026-12-12, by Claude (release review).
Status: resolved 2026-12-24
Area: sign-in, Plaid balances, sign-up approval
Symptom: none seen. (1) A double-pressed Sign in can show "pressed more than once" after the
first press already signed in. (2) A Plaid balance replaces a same-day balance saved by a
statement import (only hand-entered ones are protected). (3) Approving an account clears its
lockout by the email as stored, while axes keys lockouts by the lowercased address.
Cause: as above; (3) has no effect while sign-up lowercases emails.
Workaround: none needed.
Fix: Milestone 17. (1) The guard is skipped for a signed-in request, and its message is dropped
when the first press signed in. (2) Decided: a balance confirmed on an import is saved as your own
(manual), so Plaid's same-day balance never replaces it. (3) `reset_lockouts` gets the lowercase
address.
Resolution: a test for each.

### ISSUE-8: Unexpected Plaid data stops a whole cron run
Reported: 2026-12-12, by Claude (release review).
Status: resolved 2026-12-24
Area: Plaid sync, daily cron
Symptom: not seen yet. A malformed timestamp from `/item/get` or a validation error while
saving a bank's status would stop that cron run instead of skipping one bank connection.
Cause: the new Plaid calls only catch `Unreachable` and `PlaidError`; `sync_stale` has no
per-item guard (the same was already true of `/accounts/get`).
Workaround: none needed; the next cron run or Sync now retries.
Fix: Milestone 17. An unreadable date in Plaid's status answers counts as no answer, and
`sync_stale` catches any error per bank connection, logs its type only and goes on.
Resolution: tests cover a bad date and a failing connection beside a working one.

### ISSUE-7: Every Plaid sync writes an audit event per bank connection
Reported: 2026-12-12, by Claude (release review).
Status: resolved 2026-12-24
Area: Plaid sync, change log
Symptom: expected, not yet seen: the change log fills with automatic "Changed Plaid item" rows.
Cause: `sync._sync_balances` saves `/item/get`'s update times through `services.update`, which
audits any changed field, and those times change on almost every sync.
Workaround: none needed; filter the change log by "You" or "AI".
Fix: Milestone 17. `PlaidItem.UNAUDITED_FIELDS` (cursors, sync and update times, the bank's
reported status) are saved by `services.update` without an audit event.
Resolution: a test syncs twice with new update times and no new event; `status` changes are still
logged.

### ISSUE-5: A Wealthsimple PDF that mentions BMO is read as a BMO statement
Reported: 2026-12-04, by Claude (building the demo data).
Status: resolved 2026-12-24
Area: imports (PDF statements)
Symptom: a Wealthsimple Cash PDF with a row like "Transfer in from BMO" is saved with parser
bmo_pdf, so the review would warn that the file's bank isn't the account's institution.
Cause: `parsers/pdf.py` takes the first bank in `BANKS` whose name appears anywhere on page 1,
and BMO is checked first; a transaction description counts as much as the letterhead.
Workaround: none needed to import: the rows read correctly and only the bank label and warning
are wrong. The demo's statements say "Transfer in from chequing".
Fix: Milestone 17, statement intake (branch claude/stoic-fermi-xuk5qd). `parsers/pdf.py` names the
bank from the lines above the table, not from the transactions.
Resolution: a Wealthsimple PDF with "Transfer in from BMO" reads as Wealthsimple; a test covers it.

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
