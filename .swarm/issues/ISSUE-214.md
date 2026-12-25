# ISSUE-214: Very large amounts break in the middle, and one long name pushes Home wider than the screen
Status: READY_FOR_RETEST
Severity: S3
Owner: fixer-small
Area: Home, Budgets, Monthly plan, Goals
Tester: 2, cycle 1
Rubric: 11, 4

## Persona and goal
Someone buying a home enters real amounts, or a bank sends a long merchant name with no spaces.

## Steps to reproduce
1. demo@example.com, 1280 wide, light (script: t2/names.js).
2. Add a budget and a goal of 1000000, and a purchase of 999999.99 whose merchant and category are one long word (60 letters or more).
3. Open Home, Budgets, Monthly plan, Goals.

## Expected, and what happened
Expected: an amount stays on one line (smaller if it must), and a long name wraps or is cut with "...".
Happened, twice:
- Budgets and Monthly plan: "$1,000,623.5" with the last "7" on the next line, the same for four other tiles.
- Home is 1,375 px wide on a 1,280 screen. The latest-transactions card covers the right side of "Coming up", so its amounts read "+$618.40" cut in half. The merchant wraps; the category under it doesn't.
- Goals: the name takes the whole table and Per month, Per week and Status are gone.
Amounts above $1,000,000 on the tiles are the likelier half of this. Screenshots: t2/shots/w_home.png, w_bud.png, w_plan.png, w_goal.png.

## Suspected files and cause
`static/css/app.css`: the tiles' amount allows breaking anywhere (the 2026-12-24 decision "Tables become lists on phones" says amounts never break), the `.ledger` small line has no wrapping rule, and Home's grid columns need `minmax(0, 1fr)`.

## History
- cycle 1: logged
- cycle 1: fixed in 9b6557e. Amounts never break, a name with no spaces wraps (Home, Insights, Budgets, Goals, Trips), Goals shows all its columns at 1280, and Edit no longer lies over a long name on a phone.
- tester 2, cycle 3: reopened at 1705d6a. See Retest notes.

## Retest notes
- tester 2, cycle 3 (1705d6a): The steps in this ticket pass: at 390 and 1280 nothing is wider than the screen on 13 pages, long names wrap, Goals has all its columns, and amounts up to $9,907,396.53 stay on one line everywhere. One case is left: from ten million up, the big tiles still break before the last digit. With a savings account of 12345678.90, "$12,353,075.4" and "3" on Home's Net worth (390 and 1280) and on Net worth today and Assets (390). A smaller font for longer amounts, or no break at all, would do it. Screenshots: t2/shots/x1280_.png, x390_net-worth_.png.
- fixer 7: fixed in d5fff17. Tens of millions fit every tile at 360, 390, 820 and 1280; longer amounts use the padding and never break.
