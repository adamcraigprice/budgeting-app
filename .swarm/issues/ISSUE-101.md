# ISSUE-101: I typed my balance on the review and it was thrown away
Status: VERIFIED
Severity: S1
Area: Import review, balance box
Tester: 1, cycle 1
Rubric: 8, 7, 2

## Persona and goal
Sam, first statement ever. The review says "Set the balance on Dec 22 to $ ___. This file doesn't say. Add it if you know it." Sam knows it and types it.

## Steps to reproduce
1. A user with no accounts (sam.shop@example.com / Maple-Bakery-77, or empty@example.com), 1280 wide, light.
2. On Home, drop `t1/samples/bmo-chequing-2026-12.csv`, press "Review 4 transactions".
3. Type 1850.25 in the balance box. Don't touch the small tick box left of it.
4. Press "Import 4 rows", then open Accounts and Home.

## Expected, and what happened
Expected: a typed balance is saved (typing it is the answer), so the account and net worth show $1,850.25.
Happened (2 of 2 tries): "Imported 4 transactions", nothing about the balance. Accounts says "No balance yet", Home's Net worth says "Add an account balance to see this". The amount is gone without a word, because the box beside it stayed unticked. Screenshots: t1/shots/j2-review-bal.png (typed, unticked), t1/shots/j2-accounts.png.
The recap also never says that no balance was saved, or offers to add one.

## Suspected files and cause
`apps/imports/forms.py` `ReviewForm.closing()` skips any amount whose `save_balance_*` isn't ticked, and `clean()` only complains about the opposite (ticked, empty). `static/js/imports.js` `importReview` doesn't tick the box when an amount is typed. Without JavaScript the server should also count a changed amount as "save it".

## History
- cycle 1: logged
- fixer 5: 48a95b5. With nothing to count from, the box has no tick beside it: a typed balance is saved. When there is a tick, typing ticks it (clearing unticks); without JavaScript, a new amount left unticked over an existing balance is asked about. The recap lists accounts with no balance, with a link to add one.
- fixer 5: 0553541 on top: a file with no dates offers no balance (would have broken the review page).
- cycle 1 retest: a typed balance is saved, named on the summary and in net worth ($1,850.25); typing ticks, clearing unticks, without JavaScript an unticked new amount is asked about and kept; a file's own balance is used. Replacing a balance on a day that has one is saved but never confirmed: ISSUE-502 (tester 1, 689c8fc)
