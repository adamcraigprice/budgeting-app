# ISSUE-418: The follow-up buttons are missing after the most common answers, and odd after others
Status: VERIFIED
Severity: S3
Owner: fixer-cards
Area: Assistant, follow-up buttons
Tester: 4, cycle 1
Rubric: 2, 5

## Persona and goal
The owner asks what they spent and looks for where to go next.

## Steps to reproduce
demo@example.com: "how much did i spend this month", "am i over budget", "How am I doing this month?". Then "biggest purchase this month?".

## Expected, and what happened
Expected: under a spending answer, "How does that compare with last month?" and "Where could I cut back?".
Happened: no buttons under any answer about spending or budgets (every time), though they're written for them. After "biggest purchase this month?", "what did i buy on dec 18" and "how much did i spend on my dog" the only button is "How much is that in total this year?", which makes no sense there. After "what if I cancel spotify too": "What if I cancelled the priciest one?". Screenshots: t4/shots/q1-0.png, q1-3.png.

## Suspected files and cause
`apps/ai/views.py` `_follow_ups()` looks the saved label up in `TOOL_LABELS` ("Spending"), but `run_tool` saves "Spending, December 2026" and "Budgets, December 2026" (and "Scenario, 6 months"), so nothing matches. Match on the part before the comma, or save the tool's name. For `find_transactions`, offer the yearly total only when the search was for a merchant or category.

## History
- fixer-cards: cycle 1: labels match on the part before the comma; the yearly total only for a merchant or category; a scenario's own follow-up alone (bdcff9e)
- cycle 1: logged (server at e77385e, GLM-5.4 on OpenCode Go unless said otherwise)
- tester 4, retest at a273b3f with fake answers, no live AI: spending, budget, account and goal answers have their buttons; the yearly total only after a merchant or category search; a scenario offers "How long would my savings last with that?".
