# ISSUE-311: A save that fails looks like nothing happened
Status: VERIFIED
Severity: S2
Owner: fixer-shell
Area: All forms with a mistake only the server finds
Tester: 3, cycle 1
Rubric: 2, 3, 12

## Persona and goal
The owner adds pay with an end date before the start.

## Steps to reproduce
demo@example.com, 390 x 844 phone, light.
1. /planning/income/new/, fill it in with an end date before the start date, press Save.

## Expected, and what happened
Expected: the page opens at the first problem, or says at the top "Not saved: check the end date" with a jump to it.
Happened: the page comes back at the top looking the same, with focus on nothing. The message sits by the field at about 975 px, below the fold. A screen reader says nothing either. The messages themselves are good, sit next to their field, and what was typed is kept. All long forms behave this way. Screenshot: t3/shots/j4c-0.png.

## Suspected files and cause
No error summary and no focus on the first field with `aria-invalid`. A few lines in `static/js/layout.js` on load, or `autofocus` on the first invalid field in the shared form template.

## History
- cycle 1: logged
- fixer 7: a form with a mistake opens at the first field to fix, focused, with any closed section around it opened; a message about the whole form gets the focus when no field is wrong. Commit f55e491.

## Retest notes
- tester 3, retest on 09f0f74: pay ending before it starts: the form opens at End date (463 px), focused, the message above it, everything kept. t3/shots/rfm.png.
