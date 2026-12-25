# ISSUE-115: "Put by $174.78 a month to reach $3,000.00 by 21 Aug 2027" isn't enough to get there
Status: VERIFIED
Severity: S1
Area: Goals, Insights, Monthly plan
Tester: 1, cycle 1
Rubric: 4

## Persona and goal
The owner took $633.69 out of the savings account their emergency fund follows, and checks what they need to put by.

## Steps to reproduce
1. demo@example.com, Dec 24, 1280 wide, light. Plan, Goals & funds, Emergency fund (follows Wealthsimple Cash).
2. Insights: "Emergency fund is behind".
3. Plan, Monthly plan, Next (January 2027), Goals.

## Expected, and what happened
Expected: one number that works. $3,000.00 − $793.30 saved = $2,206.70 left, over the 9 months the page counts = $245.19 a month.
Happened: the goal page shows "Left to save $2,206.70, Per month $174.78, 9 months left": 9 × 174.78 = $1,573.02, which is $633.68 short. The insight promises "Put by $174.78 a month to reach $3,000.00 by 21 Aug 2027". January's plan then asks for $253.99. Three places, two amounts, and the first can't reach the goal. Safe to spend today uses the low one too. Screenshots: t1/shots/j5-goal.png, t1/shots/j5-plan-next.png, t1/shots/j5-insights.png.

## Suspected files and cause
The per-month amount is fixed from what the goal held when the month began (docs/decisions.md, 2026-10-26 "Sinking funds", my call 2, so it stays put while you save). That works when money is added, but not when the balance drops during the month. The amount could be recomputed when the goal holds less than it did when the month began (`apps/budgets` fund maths), and the insight's sentence has to be true for the number it prints.

## History
- cycle 1: logged
- fixer 6: fixed in 160727b. The monthly amount is worked out from what the fund holds now when that's less than at the month's start; the insight and the goal page say the same figure.
- cycle 1 retest: $245.19 on the goal, the Goals list, the insight and January's plan; $2,206.70 over 9 months by hand is the same (tester 1, 689c8fc)
