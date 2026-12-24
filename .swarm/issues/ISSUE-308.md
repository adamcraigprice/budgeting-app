# ISSUE-308: The phone's Back button leaves the page instead of closing the assistant
Status: IN_PROGRESS
Severity: S2
Owner: fixer-phone
Area: Assistant sheet
Tester: 3, cycle 1
Rubric: 10, 8

## Persona and goal
The owner opens the assistant from Transactions, reads, and presses Back to return to the list.

## Steps to reproduce
demo@example.com, 390 x 844 phone, light.
1. Home, See all (Transactions), tap Assistant.
2. Press the phone's Back.

## Expected, and what happened
Expected: the sheet fills the whole screen, so Back closes it and the list is still there.
Happened: Back goes to Home. The place in the list is lost. Escape and Close both work and keep the place. Search opened from the magnifier behaves the same way. Screenshot: t3/shots/j1f-3.png.

## Suspected files and cause
`static/js/dock.js` `show()` (and `palette.js`) add no history entry. On phones, `history.pushState` when opening and close on `popstate`.

## History
- cycle 1: logged
