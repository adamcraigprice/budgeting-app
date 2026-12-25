# ISSUE-804: The assistant is told my Groceries budget is $0.00. It is $55.00 a week
Status: READY_FOR_RETEST
Severity: S2
Owner: fixer-cards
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
- fixer-cards: retest of cycle 1: get_spending uses get_budgets' line and amounts; the check-in and the monthly summary send the amount set, with the carry in words (c718612)
- retest of cycle 1: logged at a273b3f, found with fake model answers
