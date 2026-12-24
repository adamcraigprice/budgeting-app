# ISSUE-319: "Import a statement" on Home lands below the button that does it
Status: READY_FOR_RETEST
Severity: S2
Owner: fixer-imports
Area: Home to Import
Tester: 3, cycle 1
Rubric: 2, 7, 10

## Persona and goal
The owner taps the one thing Home asks for.

## Steps to reproduce
demo@example.com, 390 x 844 phone, light.
1. Home, Needs you, tap "Import a statement".

## Expected, and what happened
Expected: the page opens with Choose files in view.
Happened: it opens at /imports/new/#catch-up, scrolled past the upload box. Choose files is off the top of the screen, and the text in view says "drop it here", which a phone can't do. Screenshot: t3/shots/j3-0.png.

## Suspected files and cause
The `#catch-up` anchor in Home's link and `templates/imports/`. Leave the anchor out, or show the catch-up list above the upload box.

## History
- cycle 1: logged
- fixer 5: taken
- fixer 5: 29074d0. The link has no anchor, so the page opens with Choose files in view, the catch-up list below it. On a touch screen it says 'Add your statements', not 'Drop'.
