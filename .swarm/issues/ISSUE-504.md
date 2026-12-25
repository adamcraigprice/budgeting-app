# ISSUE-504: I set one budget for dining and was told I'm "$1,219.10 over your plan"
Status: VERIFIED
Severity: S2
Area: Insights, Home, weekly check-in
Tester: 1, cycle 1
Owner: fixer-money
Rubric: 4, 1, 3

## Persona and goal
Someone new sets their first budget: Dining, $60 a week.

## Steps to reproduce
1. New user with December's three statements imported, income added, rent and phone starting in January. 1280 wide, light.
2. Add a budget: Dining, $60.00, weekly. Open Home.
3. Let the weekly job run and read the check-in.

## Expected, and what happened
Expected: Home judges the budget they made ($175.95 of $265.71, on track), and nothing calls the rest "over plan" when it was never planned.
Happened: the headline says "You can spend about $7.64 today", and the first insight below is a warning: "This month is heading over plan. You've spent $1,484.81 this month, $1,219.10 over your plan's $265.71." The "plan" is the dining budget alone; the $1,484.81 is everything, rent included. The first weekly check-in repeats it as its only "Worth a look". The key number just above says it properly: "$175.95 of $265.71 budgeted, $1,308.86 outside your budgets". Anyone who starts with one budget sees this. Screenshots: t1/shots/a10-home.png, t1/shots/a11-read1.png.

## Suspected files and cause
`apps/insights/cards.py` `projection_cards()` compares all spending with the plan (`projection.over_plan`), however little of it the plan covers. It could stay quiet until the plan covers most of the usual spending, or compare only the planned categories.

## History
- cycle 1 retest: logged
- fixer 6: landed in c8be9ba, ready to retest: the card shows when it did, but when most of the spending has no budget or planned bill it says "Your plan covers $265.71 of this month's $1,484.81: only Dining has a budget", with Add budgets, not as a warning; Home's number, Trends and the check-in agree. QUESTION for the owner: stay quiet about "over plan" until the plan covers at least half of the spending? yes/no. Proposal: yes. It would change the logged decisions "Proactive insights" (c) and "Remaining graphs on a Trends page" (2026-10-28).
- cycle 1 retest 2: the landed parts work, as a new person at 390: the card is a note, not a warning ('Most of this month isn't in your plan'), names Dining, and Add budgets opens the budget form; the check-in says the same. The amount in it is wrong: ISSUE-511. The owner's question stays open (tester 1, 9528242)
- owner's answer, Dec 25: yes. No "over plan" card or warning until the plan covers at least half of the month's spending; Home's tile and Trends keep the calm "your plan covers" wording until then
- fixer 6: 70c37c3: while the plan covers less than half of what's spent or due (exactly half counts as covered), there is no insight card, no red, and the check-in and the AI get no over-plan figure; Home's number and Trends say 'your plan covers X of Y', each with Add budgets. At half or more, as before.
- retest at 1f9f8ca (orchestrator), a new person with one $60 dining budget: no card and no red; Home and Trends say "your plan covers $175.95 of the $1,325.95 spent so far" with Add budgets. VERIFIED.
