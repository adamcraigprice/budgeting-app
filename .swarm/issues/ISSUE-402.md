# ISSUE-402: "What's safe to spend today" says $20.36 while Home says $0.00
Status: VERIFIED
Severity: S1
Owner: fixer-ai
Area: Assistant, safe to spend
Tester: 4, cycle 1
Rubric: 4, 5

## Persona and goal
The owner asks for the app's own headline number.

## Steps to reproduce
demo@example.com as seeded, Dec 24, new chat each time:
1. "whats safe to spend today" (twice)
2. "how much can i spend today"

## Expected, and what happened
Expected: Home's number and its reason: $0.00, because the budgets leave $18.49 a day but funds and goals still need more this month.
Happened: 3 of 3 wrong. "Your budgets for today allow $20.36 in total"; "Today's daily budgets leave $20.36 to spend"; "The app doesn't give one 'free to spend today' number, but ... $20.36 left in total". The last one denies that the number on Home exists. $20.36 is a one-day share of each budget, ignoring what's already overspent and the money funds need. 10 to 21 s. Screenshot: t4/shots/k-safe.png.

## Suspected files and cause
No tool returns safe to spend. `prompt_data.budgets()` with period "daily" gives converted daily shares, and the model adds them up as the answer. Return `apps/budgets/rollover.py` `today_for()` (headline, per day before funds, what funds and goals take) from the budgets tool, or put it in `financial_profile`, and say in the tool's description that it is the answer to "can I spend" questions. ISSUE-123 needs the same number.

## History
- cycle 1: logged (server at e77385e, GLM-5.4 on OpenCode Go unless said otherwise)
- tester 4: 1ac8b46 (ISSUE-123) adds a get_safe_to_spend tool, which may settle this too. Not checked: my server was still at e77385e. Retest with these exact words.
- fixer-ai, settled by 1ac8b46 (get_safe_to_spend). "whats safe to spend today", 2 of 2 now say $0.00 with Home's reason, 6.5 and 8.5 s; before, 0 of 3 in 10 to 21 s.
- tester 4, retest at a273b3f with fake answers, no live AI: the tool's answer is Home's: "$0.00 is safe to spend today ... Your budgets leave $18.49 a day, but your goals and sinking funds still need $39.72 a day". Matches the database, nothing private in it, and all three wordings get the tool at the first step.
Live check: "whats safe to spend today", expect $0.00 with that reason (Home's figure on the day)
- live, Dec 28 at 5619914, GLM-5.4 (orchestrator): "$0.00 is safe to spend today", with the budgets, goals and Groceries reasons, word for word Home's figures. 13.9 s, the first question after the server started. VERIFIED.
