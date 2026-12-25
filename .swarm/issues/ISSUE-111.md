# ISSUE-111: Entertainment is "over by $12.33" in red, but the same page says $71.15 is available and $3.60 a day is safe to spend
Status: VERIFIED
Severity: S1
Area: Budgets, Home, Insights (rollover)
Tester: 1, cycle 1
Rubric: 4, 3

## Persona and goal
The owner checks which budgets are over on an ordinary day.

## Steps to reproduce
1. demo@example.com, 1280 wide, light, today Dec 24. Entertainment is $30 a month with "Carry forward".
2. Home: "Groceries is $80.16 over, and 1 more is over" and the insight "Entertainment is over budget: $42.33 of $30.00, $12.33 over".
3. Budgets, Monthly: the row says "$42.33 of $30.00, Over by $12.33" in red, and "Left $26.74" adds it up as over.
4. Same page, "Safe to spend today", "How it's worked out": "Entertainment: $71.15, incl. $41.15 carried in, spent $42.33, $3.60 a day".

## Expected, and what happened
Expected: with carry forward, last months' $41.15 belongs to this month's budget, so Entertainment has $28.82 left and isn't over, everywhere.
Happened: the headline, the red bar, the alert on Insights, "Left" and the "Why?" question all ignore the carry, and the worked-out table counts it. One page gives both answers. The same goes the other way: this week's Groceries is really $0.00 (after a $117.15 overspend carried in), but the Weekly view shows a full $55. A person who chose carry forward to be allowed to spend their leftovers gets told off for doing it. Screenshots: t1/shots/j5-budgets.png, t1/shots/j5-home.png.

## Suspected files and cause
`apps/budgets/summary.py` overview rows (`amount`, `over`, `left`) use the budget's plain amount; only the safe-to-spend rows add the carry. `apps/insights/cards.py` `budget_cards()` and `apps/insights/home.py` headline read the first one. docs/decisions.md 2026-10-26 "Rollover and safe to spend" says "leftover adds to the next period".

## History
- cycle 1: logged
- fixer 6: fixed in 8c7f04d (check-in and summary wording in 8757993). A budget that carries forward counts its leftover ("$42.33 of $71.15 incl. $41.15 carried in, $28.82 left") and an overspend carried in, on Budgets, Home, cards, check-ins, the import recap and to the AI.
- cycle 1 retest: Entertainment $42.33 of $71.15 incl. $41.15 carried in, $28.82 left on Budgets, Home, the check-in and the summary; no red, no 'over'; the totals add up by hand (tester 1, 689c8fc)
