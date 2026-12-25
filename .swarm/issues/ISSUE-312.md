# ISSUE-312: The field I forgot is hidden behind the top bar
Status: VERIFIED
Severity: S2
Owner: fixer-shell
Area: All add forms on a phone
Tester: 3, cycle 1
Rubric: 10, 2, 12

## Persona and goal
The owner presses Save with a field still empty.

## Steps to reproduce
demo@example.com, 390 x 844 phone, light.
1. /transactions/new/, scroll down, press Save without filling anything in.
2. The same on /banking/accounts/new/, /budgets/funds/new/, /planning/income/new/, /planning/expenses/new/ and /planning/terms/new/school/.

## Expected, and what happened
Expected: the empty field and its label in view, with the message on it.
Happened: the browser scrolls the field to the very top, under the 57 px bar (field at 0 to 41 px). On Add a transaction the missing Account is out of sight and the bubble "Please select an item in the list" sits on Date. On /budgets/new/ and /planning/goals/new/ only the label is hidden. Screenshots: t3/shots/j1d-2.png, j1d-3.png.

## Suspected files and cause
The sticky header in `static/css/app.css` (about line 241) with no `scroll-padding-top` on `html`. The bottom bar needs `scroll-padding-bottom` too.

## History
- cycle 1: logged
- fixer 7: fields keep clear of the phone's top and bottom bars when brought into view, with their label (Account on Add a transaction: label at 123 px, field at 152 px, bar ends at 57 px). Commit f55e491.

## Retest notes
- tester 3, retest on 09f0f74: empty Save on 8 forms at 390 px: the field lands at 152 px with its label at 74 to 123 px, clear of the 60 px bar, and the bubble points at it. t3/shots/rfm.png.
