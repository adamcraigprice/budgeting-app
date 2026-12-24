# ISSUE-103: A file from a new bank says "None of your accounts fits", then makes me pick one
Status: VERIFIED
Severity: S2
Area: Statement import, "Goes into"
Tester: 1, cycle 1
Rubric: 7, 1, 2

## Persona and goal
Sam has one account (BMO chequing) and drops the files of their second and third bank.

## Steps to reproduce
1. A user with one BMO chequing account (import `t1/samples/bmo-chequing-2026-12.csv` first), 1280 wide, light.
2. On Home, drop `cibc-visa-2026-12.csv` and `wealthsimple-cash-2026-12.pdf` together.
3. Press "Review 33 transactions".

## Expected, and what happened
Expected: the same as for the very first file, where "New account…" was already picked with the name, type and bank filled in. The app has just worked out that no account fits, so a new one is the only sensible answer.
Happened: both rows show "Pick an account" with an orange "None of your accounts fits. The file says CIBC credit card". The only real account in the list is BMO chequing, the wrong one, so the obvious wrong turn is to put a CIBC card into it. Pressing the main button only adds a line of plain text squeezed under the last card: "Pick the account for every file." Two extra picks for two files. Screenshot: t1/shots/j2-two-files.png, t1/shots/fail.png.

## Suspected files and cause
`apps/imports/intake.py` `_no_match()` (no account fits, `new_account_for(details)` is already filled in) and the "Goes into" default in `static/js/imports.js`, which only preselects "New account…" when the user has no account at all.

## History
- cycle 1: logged
- fixer 5: 862d2dc. No account fits: 'New account…' is preselected with name, type and bank filled in, and says why. Same bank and type but other last 4 digits: still asks (the card may have a new number). A missing pick is named in a box above the button and the list is scrolled to and focused.
- cycle 1 retest: two files from one new bank share one new account; CIBC and Wealthsimple beside an existing BMO start on New account, filled in; a later file goes to the account that fits; discard and undo clean up (ISSUE-122) (tester 1, 689c8fc)
