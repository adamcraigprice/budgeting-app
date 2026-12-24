# ISSUE-102: The first month's "usual pace" and first insight are based on three days of last month
Status: VERIFIED
Severity: S1
Area: Home (Month-end projection, Insights), Trends
Tester: 1, cycle 1
Rubric: 4, 3

## Persona and goal
Sam has just imported their first statements (Dec 1 to 22, plus a card file that starts Nov 28) and looks at Home for the first time.

## Steps to reproduce
1. New user, 1280 wide, light. Import `t1/samples/bmo-chequing-2026-12.csv` only. Home: "Spent this month $1,385.64", "Month-end projection $1,385.64, at your usual pace" with 7 days still to go.
2. Import `cibc-visa-2026-12.csv` and `wealthsimple-cash-2026-12.pdf` (rows from Nov 28). Home: "Spent this month $1,484.81", "Month-end projection $1,543.26, at your usual pace".
3. Look at Insights on the same page.

## Expected, and what happened
Expected: with no full earlier month, say there isn't enough history yet, or project from this month's own pace and say so. No "up on last month" until there is a last month to compare with.
Happened: the "usual pace" is $8.35 a day (one $25.04 grocery trip over Nov 28 to 30), while Sam spent about $62 a day this month. In step 1 the pace is $0. The first insight Sam ever sees is "Groceries is up on last month. $323.73 so far this month, $298.69 (1192.9%) more than all of November ($25.04)": November holds three days, so it isn't "all of November", and nothing is up. Screenshots: t1/shots/j2-home1.png, t1/shots/j2-home2.png.

## Suspected files and cause
`apps/insights/trends.py` `_pace()` starts at the first transaction, so a month with 3 days of data (or none, pace 0) counts as the usual pace; `templates/insights/dashboard.html` always says "at your usual pace". `apps/insights/cards.py` `category_cards()` compares with last month without checking that the data covers it. The check-in and "savings rate went up" cards may share the cause (docs/issues.md ISSUE-4 was the same kind of thing).

## History
- cycle 1: logged
- fixer 6: fixed in 89b27b9. Averages and "up on last month" count only months and weeks your transactions cover, and the month-end projection waits for 28 days of them. Home, Trends, insight cards, check-ins, summaries, budgets' usual week, the runway and the AI read the same rule.
- cycle 1 retest: with only the three sample files: no projection and no 'up on last month', and Home and Trends say why (needs a month of transactions; they start on Nov 28) (tester 1, 689c8fc)
