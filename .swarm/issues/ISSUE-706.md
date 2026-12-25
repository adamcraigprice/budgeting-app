# ISSUE-706: After a refund, Home and Trends give two different totals for the same month
Status: VERIFIED
Severity: S3
Owner: fixer-last
Area: Home, Trends
Tester: 3, on ff2598a, 390 and 1280
Rubric: figures agree with each other from page to page

## Persona and goal
Someone returned a purchase, so Shopping has more coming back than going out this month, and wants to know what December cost.

## Steps to reproduce
1. `demo@example.com`: a transaction on CIBC Student Visa, Indigo, $107.45 money in, Dec 23, 2026, category Shopping (602's steps).
2. Open Home. Compare the "Spent this month" tile with the sentence over "Spending by category".

A second way, on Trends: a user with $300.00 of groceries in each month and one $71.03 Shopping refund in December, nothing in Shopping in November.

## Expected, and what happened
Expected: one total for the month, or a word on what is left out.
- Home, demo: the budgets tile adds up to $3,232.61 ($489.38 budgeted and $2,743.23 outside), and lower down "Spent $3,303.64 in December 2026." The $71.03 apart is the Shopping refund.
- Trends, second user: "$228.97 so far" at the top, then "Spent $300.00 in December 2026, no change on November 2026." With one $5.00 Shopping purchase added in November, the same sentence says $228.97.

## Suspected files and cause
Categories below zero have nothing to draw, so they're dropped before the total is added up: `apps/insights/charts.py` line 113 (`if amount > 0`; decisions.md logs leaving them out of the donut, not out of the total) and `apps/insights/trends.py`, `month_over_month()`, line 168 (`if this > 0 or last > 0`). Adding the total up before the filter would do it.

## History
- fixer-last: both totals are added up before anything is left out. Demo with the refund: $1,377.36 on Home's tile, over the donut, and twice on Trends. The donut and bars are as before; Home's table ends with "Shopping refunded −$71.03" and Trends' table lists it too; get_spending sends the same total and the refunded category apart (6e6e151)
- retest: logged (found while on 602; not caused by its fix, as far as the code shows)
- retest at 3e9484b (orchestrator): with a $107.45 refund, Home's tile, Home's donut line and Trends all say $1,377.36; the donut leaves Shopping out and its table lists it as refunded. VERIFIED.
