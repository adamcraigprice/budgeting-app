# ISSUE-308: The phone's Back button leaves the page instead of closing the assistant
Status: VERIFIED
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
- cycle 1: fixed in dfc8ef9 (new static/js/back.js). On screens up to 899 px, opening the assistant or the search adds one history step holding only a mark; Back, Close, Escape and a reload take it away. Checked: Back closes once and the next Back leaves the page, the place in the list stays, Forward does nothing, a link pressed inside then Back lands on the page, a typed question opens the assistant and Back closes it, no extra page loads.

## Retest notes
- tester 3, retest on 09f0f74: 390 px: Back closes the sheet once and the list keeps its place (900 px down); open and close twice adds no steps; a link pressed in an answer, then Back, lands on the list, and the next Back leaves it; reload with the sheet open, search, and a question asked from search all take one Back; Forward does nothing odd.
