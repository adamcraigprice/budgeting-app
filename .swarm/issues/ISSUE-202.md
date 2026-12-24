# ISSUE-202: Saving in a second tab quietly undoes what I just changed in the first
Status: OPEN
Severity: S1
Owner: fixer-shell
Area: Every edit form (seen on transactions and budgets)
Tester: 2, cycle 1
Rubric: 8, 4

## Persona and goal
Someone with several tabs open fixes an amount in one, then adds a note in another that was opened earlier.

## Steps to reproduce
1. demo@example.com, 1280 wide, light. Add a transaction by hand: "Two Tab Shop", 12.34. Open its Edit page in tabs A and B.
2. Tab A: amount 99.99, Save.
3. Tab B (still shows 12.34): type a note, Save.
4. The same with a budget: open Edit for Transit ($50.00) in two tabs, save 75 in A, press Save in B without changing anything.

## Expected, and what happened
Expected: B keeps A's amount and adds the note, or says "This was changed a minute ago in another tab" and shows both.
Happened, twice for the transaction: B says "Transaction saved." and the amount is back to $12.34. The budget goes $75.00, then back to $50.00 with "Saved the Transit budget." The person changed one field and lost another, with a success message.

## Suspected files and cause
The edit views save every field of the form as posted. Django's `form.changed_data` compares with the database at post time, so the stale 12.34 counts as a change. A hidden "last changed" value (or hash of the starting values) on the shared form base class, checked on save, would catch it for every form at once.

## History
- cycle 1: logged
