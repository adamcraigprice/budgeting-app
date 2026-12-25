# ISSUE-804: The assistant is told my Groceries budget is $0.00. It is $55.00 a week
Status: VERIFIED
Severity: S2
Owner: fixer-last
Area: Assistant, budgets
Tester: 4, retest
Rubric: 4, 5

## Persona and goal
The owner asks what they spent on groceries.

## Steps to reproduce
demo@example.com, Dec 24, 2026. Run the tool behind "how much did i spend on groceries and dining this month": get_spending, monthly, categories Groceries and Dining.

## Expected, and what happened
Expected: "Groceries: $55.00 a week, nothing left this week after $117.15 overspent before", as get_budgets words it.
Happened: `"budgets": [{"category": "Groceries", "period": "weekly", "amount_cad": "$0.00", "spent_cad": "$0.00", "left_cad": "$0.00"}, {"category": "Coffee", "period": "daily", "amount_cad": "$0.00", ...}]`. An answer quoting it says the budget is zero, while get_budgets says $55.00 a week and $80.16 over. The check-in sends the same $0.00 but adds "after $106.33 overspend carried in". Not seen in a live answer: found by reading what would be sent.

## Suspected files and cause
`prompt_data._budget_line()` sends `row.available`, the budget after the overspend carried in, as `amount_cad`. Use the line get_budgets already writes.

## History
- tester 4, last retest at ff2598a with fake answers, no live AI: get_week_tightening sends Groceries as budget_this_week_cad "$55.00" with carried_in_cad "-$117.15", the Budgets page's own amounts; the other budgets in it match the page too. Caps, what is left, pace and savings are the same as with the code before the fix on the same data, for each of the last 60 days, with and without one-offs (791 rows, no difference).
- fixer-last: get_week_tightening sends budget_this_week_cad as the amount set ("55.00") with carried_in_cad ("-117.15") beside it, from the helper get_budgets and get_spending now share; the caps still count the overspend (d9b9e64)
- tester 4, second retest at 0ea0023 with fake answers, no live AI: get_budgets, get_spending, the profile, the check-in and the monthly summary now match the Budgets page (Groceries $55.00 a week, $117.15 overspend carried in). get_week_tightening does not: it still sends Groceries as budget_this_week_cad "$0.00", with no word of the carry-in. `apps/budgets/tighten.py` fills the cap with `row.available`, and `prompt_data.py` line 566 sends it as the budget. The cap may well need what is available; the AI needs the amount set and the carry-in too.
- fixer-cards: retest of cycle 1: get_spending uses get_budgets' line and amounts; the check-in and the monthly summary send the amount set, with the carry in words (c718612)
- retest of cycle 1: logged at a273b3f, found with fake model answers
