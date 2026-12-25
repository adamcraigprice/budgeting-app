# ISSUE-510: Undoing a balance-only import "deletes the 0 transactions it added", says it's undone, and leaves the balance
Status: VERIFIED
Severity: S3
Area: Import, undo
Tester: 1, cycle 1
Owner: fixer-small
Rubric: 7, 3

## Persona and goal
Someone pressed "Save 1 balance" for a day that already had one, sees the wrong amount and presses Undo on the Import done page.

## Steps to reproduce
1. Import `t1/mine/td-2026-12.ofx`, then `t1/mine/td-b.ofx` (same day, another balance).
2. Drop `td-b.ofx` again, type 1150.00, press "Save 1 balance". Import done: "TD chequing: $1,150.00 on Dec 22". Press Undo, then Undo import.

## Expected, and what happened
Expected: the earlier balance back, or no Undo for something it can't undo, with "Change the balance" instead.
Happened: "This deletes the 0 transactions it added, including any changes you've made to them since ... If you let it replace a balance you already had for Dec 22, 2026, that one doesn't come back." After Undo import: "Undid the import and removed its transactions", and the balance is still $1,150.00. The "if" leaves the person to work out whether that was them. Undoing the import with one new row says "the 1 transaction" and also keeps the balance. Screenshot: t1/shots/b3-ask0.png.

## Suspected files and cause
The undo page's text in `templates/imports/` is the same for every import; the replaced amount isn't kept anywhere. The page can know whether this file replaced a balance and what else it added (ISSUE-502's fix records it).

## History
- cycle 1 retest 2: logged
- fixer 7: fixed in 7137586. No rows and a replaced balance: "Change the balance" (opens at that day) in place of Undo. With rows: undo says the balance stays. Bringing the old balance back would need to store it: the owner's decision.
- cycle 1 retest 3: At 1280 and 390, from Import done and from the Imports list. Balance only: "Change the balance" in place of Undo, opening at Dec 22; typing the /undo/ address says "This import can't be undone" with the same link. Rows and a replaced balance: undo says "Your balance for Dec 22, 2026, $1,111.00, stays", removes the row and leaves the balance. Rows only: as before, the balance it added goes too, and so does the account opened for it. A balance I changed by hand after the import ($1,300.00) was kept, though the undo page doesn't mention it. (tester 1, 7e5c422)
