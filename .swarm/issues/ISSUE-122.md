# ISSUE-122: Discarding a file says "Nothing from it was added", but its new account stays
Status: VERIFIED
Severity: S2
Owner: fixer-imports
Area: Statement import, discard and undo
Tester: 1, cycle 1
Rubric: 7, 13

## Persona and goal
Sam drops a file to try it, changes their mind at the review, and discards it.

## Steps to reproduce
1. empty@example.com: drop `cibc-visa-2026-12.csv` and `wealthsimple-cash-2026-12.pdf`, keep "New account…", press "Review 33 transactions".
2. On the review, "Discard this file", "Discard", for both files.
3. Open Accounts and Home. (Also: import `bmo-chequing-2026-12.csv` as a new user, then undo the import.)

## Expected, and what happened
Expected: as it was before: no accounts. The page promises "You'll review every row before anything is added" and "Nothing from it was added."
Happened: "CIBC credit card" and "Wealthsimple chequing" stay in Accounts with "No balance yet", "Add your accounts" is ticked as done, Set up with AI skips the topic ("Done. You have 2 accounts"). The accounts are made when you press Review, before anything is confirmed. Undoing a confirmed import does the same (tried with the BMO file): the 4 transactions go, the "BMO chequing" account it opened stays, and the undo page doesn't mention it. Not tried: whether the next file from that bank then lands in the leftover. Screenshots: t1/shots/j2-accounts-after-discard.png, t1/shots/j2-discarded.png, t1/shots/j2-undo-ask.png, t1/shots/j2-accounts-after-undo.png.

## Suspected files and cause
`apps/imports/services.py` creates the new account when the files are staged; discard and undo don't remove an account the import opened that has nothing else in it (or offer to).

## History
- cycle 1: logged
- fixer 5: taken
- fixer 5: 8013918. Discarding or undoing a file deletes the account it opened when nothing else is in it (another waiting or imported file, a balance you typed, a transaction, a fund); both confirm pages say so first and the message after names it. Accounts made by hand stay. Needs migration imports 0012; imports made before it aren't touched. An account left over from before stays.
- cycle 1 retest: discard and undo of one or two files: the account goes, both pages say so first, Accounts and Getting started are back to nothing. It stays when it holds my own transaction, a balance I typed later, or another file (imported or waiting), and none of those were touched (tester 1, 689c8fc)
