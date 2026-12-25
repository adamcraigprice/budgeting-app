# ISSUE-808: The AI is told a whole month's Coffee and Groceries spending is "This week"
Status: READY_FOR_RETEST
Severity: S2
Owner: fixer-last
Area: Monthly summary, AI data
Tester: 4, second retest
Rubric: 4, 5

## Persona and goal
Someone reading November's summary, written by the AI.

## Steps to reproduce
1. Demo user on Dec 24: build November's figures (`summaries.numbers`) and pass them through `prompt_data.monthly_summary`.
2. Read the budgets rows.

## Expected, and what happened
Expected: "November" on every row, as Dining and Transit have.

Happened: daily and weekly budgets carry the whole month's amounts with the period "This week": Coffee $49.66 of about $75.00, Groceries $220.71 of about $235.71. The AI could write "Groceries was $220.71 this week". The amounts are right, and the page's own table doesn't show the period, so only the text the AI writes is at risk. No AI summary was generated to see it.

## Suspected files and cause
`apps/insights/checkins.py`, `_budgets()`: it labels every budget not set by the month "This week". `apps/insights/summaries.py` line 342 calls it with a month. The label came in with 11b2a76.

## History
- fixer-last: `_budgets()` names the month on every row when it is given a month ("November"); a check-in still says "This week" for daily and weekly budgets (ed39cb9)
- logged at 0ea0023, found with fake model answers, no live AI
