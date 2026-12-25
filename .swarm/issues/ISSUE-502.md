# ISSUE-502: I pressed "Save 1 balance" and the page said "Nothing new to import", though it changed my balance
Status: VERIFIED
Severity: S2
Area: Import review, balances
Tester: 1, cycle 1
Owner: fixer-small
Rubric: 4, 7

## Persona and goal
Sam drops a statement for a day that already has a balance, and corrects the balance.

## Steps to reproduce
1. Import `t1/mine/td-2026-12.ofx` (states $1,204.55 on Dec 22; opens "TD chequing"). 1280 wide, light.
2. Drop `t1/mine/td-b.ofx` (same day, states $1,180.55). The review says "This day already has another balance, so tick it to replace that. It was $1,204.55."
3. Type another amount. If its rows are in already, the button reads "Save 1 balance". Press it. Open Accounts.

## Expected, and what happened
Expected: "Updated 1 balance", and "TD chequing: $1,150.00 on Dec 22, in your net worth", as for a day without a balance.
Happened: the balance and net worth do change ($1,204.55 to $1,111.00, then $1,111.00 to $1,150.00), but the page says "Nothing new to import." and "Nothing here is waiting for review", with no word about the balance (2 of 2). When there are new rows too, it says "Imported 1 transaction." and What changed leaves the balance out (seen on 42511b0). On a day without a balance it does say "Updated 1 balance" (CIBC, $500.00 owed on Dec 23). Undo says a replaced balance doesn't come back, so this is the one case where the person most needs to be told. Screenshot: t1/shots/a7-same.png.

## Suspected files and cause
`apps/imports/views.py` (about line 381) counts `batch.balance_snapshot_id`, and `apps/imports/recap.py` `balances()` lists the same; a replaced snapshot isn't linked to the batch, so neither sees it. Not caused by the ISSUE-101 fix, which only made it easier to reach.

## History
- cycle 1 retest: logged
- fixed in 09f0f74: a replaced balance is counted in the message and listed in What changed; a balance-only import gets the Import done page
- cycle 1 retest 2: same-day balance replaced twice: with a new row 'Imported 1 transaction. Updated 1 balance.', alone 'Updated 1 balance.', and What changed names the amount and the day both times; net worth agrees. Undoing a balance-only import: ISSUE-510 (tester 1, 9528242)
