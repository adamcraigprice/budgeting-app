# ISSUE-322: Many things to tap are smaller than a fingertip
Status: IN_PROGRESS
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
