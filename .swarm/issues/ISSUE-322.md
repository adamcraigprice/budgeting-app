# ISSUE-322: Many things to tap are smaller than a fingertip
Status: VERIFIED
Severity: S2
Owner: fixer-phone
Area: Whole app on a phone
Tester: 3, cycle 1
Rubric: 10, 12

## Persona and goal
The owner uses the app one-handed on a moving bus.

## Steps to reproduce
demo@example.com, 390 x 844 phone, light. Sizes measured in the browser.

## Expected, and what happened
Expected: 44 px for anything pressed often.
Happened, most used first:
- Transactions and Home: only the merchant's name opens a row (about 20 px high); the rest of the row does nothing.
- The category picker on a row: 29 px.
- Dismiss, Change, Edit, Delete and "See all" links: 17 to 25 px. Settings and Sign out in the account menu are the same kind of small link, close together.
- Search icon: 32 x 40. Ask chips and small buttons: 32. Tick box on the import review: 18.
- Standard buttons, Save included: 40.
Screenshots: t3/shots/m25.png, m27.png.

## Suspected files and cause
`static/css/app.css`: button and `.small` heights, `.quiet` selects, inline links in rows. Under 700px: `min-height: 2.75rem` on controls, a stretched link over the row (picker above it), and padding on row actions.

## History
- cycle 1: logged
- 2026-12-25 fixer-phone: buttons and fields are 44px on a phone or touch screen; small buttons, links and chips keep their look and are pressed past their edges; a transaction, coming bill or Home number opens from anywhere in the row (layout.js). Checked at 390 with touch on 24 pages: no drawn control is covered by a neighbour's area; text in a row can be selected; 1280 with a mouse is pixel-identical on 8 pages. 'Dismiss' on an insight is 34px tall, because 'Ask about this' is right beside it.

## Retest notes
- tester 3, retest on 09f0f74: 390 px, 13 pages, every control's box sampled: none is covered by a neighbour, pickers and side-by-side buttons keep their own press, buttons and fields are 44 px, small ones 40 or more (Dismiss 34, See budgets 38, links inside sentences 18 to 26). Presses 5 px above or below a picker open the row, on it the picker. Leftover, logged as ISSUE-701: in Transactions the strip right of the picker, about 145 x 44 px under the amount, does nothing, because the picker's form fills the row's width and static/js/layout.js skips presses on 'form' (taking 'form' out of that list would do).
