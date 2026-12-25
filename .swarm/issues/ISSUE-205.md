# ISSUE-205: Home says "Spent this month $596.83" and, further down, "Spent $1,484.81 in December 2026"
Status: VERIFIED
Severity: S2
Owner: fixer-money
Area: Home, key numbers
Tester: 2, cycle 1
Rubric: 4, 3

## Persona and goal
The owner wants one answer to "how much have I spent this month?"

## Steps to reproduce
1. demo@example.com after a reset, 1280 wide, light, Home.
2. Read the second big number, then scroll to December 2026, "Spending by category".

## Expected, and what happened
Expected: "Spent this month" is what was spent this month: $1,484.81, with "$596.83 of $664.72 budgeted" under it.
Happened: the big number is $596.83, the part that falls in budgeted categories. The rest is in the small line: "of $664.72 budgeted ($41.15 carried in), plus $887.98 outside your budgets". Rent and phone are missing from the number people read first, so it says 40% of the truth. Trends and the category table on the same page say $1,484.81. The third number, "Month-end projection $1,655.26", is on the full basis too, so next to $596.83 it looks as if $1,058 will be spent in the last week. Screenshot: t2/shots/re_home.png.

## Suspected files and cause
`templates/insights/dashboard.html` around line 37 shows the budgets overview's `spent`. No decision asks for it: the Home decisions (2026-11-17, 2026-12-24) only say the four numbers are today's.

## History
- cycle 1: logged
- fixer 6: fixed in 6f99bc2. The big number is everything spent this month, $1,484.81; under it "$596.83 of $664.72 budgeted ($41.15 carried in), $887.98 outside your budgets".
- tester 2, cycle 2: VERIFIED at f796469. Home's big number is $1,484.81, the same as its category table, Trends and the database; $596.83 + $887.98 under it adds up.
