# ISSUE-602: After a refund, Budgets says I spent "$-71.03 of $100.00"
Status: VERIFIED
Severity: S3
Area: Budgets, Home
Tester: 2, cycle 3 retest (7e5c422)
Owner: fixer-last
Rubric: 1, 4

## Persona and goal
Someone returns last month's purchase, so Shopping has more coming back than going out this month.

## Steps to reproduce
1. `demo@example.com`, 1280 wide, light. Add a transaction: CIBC Student Visa, Indigo, $107.45 money in, Dec 23, 2026, category Shopping.
2. Spending, Budgets, monthly. Then weekly.

## Expected
"−$71.03 of $100.00", with the minus before the dollar sign as everywhere else (ISSUE-112 fixed the same thing in the summary; ISSUE-704, still open, is Net worth's, so the two could be fixed together).

## Actual
- Monthly: the Shopping row says "$-71.03 of $100.00".
- Weekly: the Spent tile says "$-41.60" and the row "$-71.03 of ≈$23.01".
- If refunds outweigh the whole month (only seen with a very large made-up amount), Home writes "$-123,456,173.88 of ... budgeted" and the projection tile "$-123,455,115.62", next to a correct "−$123,455,283.90".

Screenshot: t2/shots/i602.png.

## Suspected cause
`templates/budgets/overview.html` (lines 34, 41 and 58) writes `${{ ...|money }}`. The `signed_money` filter puts the sign first. Home's Spent this month and Month-end projection tiles need the same.

## History
- fixer-last: 704 and 602 fixed together: every figure that can fall below zero is signed (Net worth, Home, Budgets, safe to spend, Trends, Runway, check-ins, summaries); an overpaid card adds in "By type" and Runway; the minus stays on the amount's line in the tiles (90a49a1)
- tester 2, cycle 3 retest: logged

## Retest notes
- tester 3, retest on ff2598a: ticket's steps on the demo user at 1280: '−$71.03 of $100.00' monthly, and −$41.60 and '−$71.03 of ≈$23.01' weekly. A user whose refunds outweigh the whole month: Home, Budgets (monthly, weekly, daily) and Trends all put the minus first at 390 and 1280. The month's total differs between two places on Home and Trends after a refund: logged as 706.
