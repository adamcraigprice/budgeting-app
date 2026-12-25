# ISSUE-511: "Most of this month isn't in your plan. Your plan covers $1,328.57 of this month's $1,484.81"
Status: VERIFIED
Severity: S3
Area: Insights, Home, weekly check-in
Tester: 1, cycle 1
Owner: fixer-small
Rubric: 4

## Persona and goal
Someone new with one budget, for dining, reads the insight on Home.

## Steps to reproduce
1. New user with December's three statements imported, Lazeez Shawarma left uncategorized (dining spent: $126.73 of $1,484.81), rent from Jan 1. 390 wide, light.
2. Add a budget: Dining, $60.00 weekly. Open Home, and read the weekly check-in.
3. Change it to $300.00 weekly. Open Home.

## Expected, and what happened
Expected: what the plan covers of the money spent: "$126.73 of this month's $1,484.81", both times.
Happened: "Your plan covers $265.71 of this month's $1,484.81: only Dining has a budget" (Home and the check-in), then "$1,328.57 of this month's $1,484.81", under the title "Most of this month isn't in your plan". It prints the size of the budget, not the spending it covers, so a bigger budget makes the sentence contradict its title. The key number above says "$126.73 of $1,328.57 budgeted, $1,358.08 outside your budgets". Screenshots: t1/shots/b8-card.png, t1/shots/b10-card.png.

## Suspected files and cause
From the ISSUE-504 fix (c8be9ba): `apps/insights/cards.py` `_mostly_unplanned_card()` prints `projection.planned`. The rule that shows it, `mostly_unplanned`, already uses `unplanned`; the total less `unplanned` is the covered part.

## History
- cycle 1 retest 2: logged
- fixer 7: fixed in 040662f. "Your plan covers $126.73 of the $1,484.81 spent so far this month" on the card, Home, Trends, the check-in and in the AI's data.
- cycle 1 retest 3: New person, the three December files, Lazeez Shawarma left uncategorized. With Dining at $60 and at $300 weekly, Home, Insights and the weekly check-in all say "Your plan covers $126.73 of the $1,484.81 spent so far this month: only Dining has a budget.", under "Most of this month isn't in your plan" on Home and Insights. At 390 and 1280. The check-in is the app's own text (AI off); I didn't read the AI's version. The $300 check-in was written after I cleared the week's done mark in my test database. (tester 1, 7e5c422)
