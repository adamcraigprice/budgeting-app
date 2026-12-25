# ISSUE-801: I corrected the day, or the shop, and both cards are still waiting
Status: OPEN
Severity: S2
Owner: fixer-cards
Area: Assistant, proposals
Tester: 4, retest
Rubric: 8, 4

## Persona and goal
The owner adds a purchase and corrects it. The amount works since ISSUE-421; the day and the place don't.

## Steps to reproduce
demo@example.com, 1280 wide, one chat, AI answers faked with the matching add_transaction call:
1. "sorry 17" ($17.00 Lunch today)
2. "no, it was yesterday"
3. "it was lunch at subway"

## Expected, and what happened
Expected: one card to confirm, the older ones marked Replaced, as when the amount is corrected.
Happened: three cards, all "Waiting for you" with a working Confirm: Lunch today, Lunch yesterday, Subway today. Nothing links them. Confirming two records the same lunch twice, and the warning about a second one only looks at the same day. Screenshot: t4/shots/r421-day-place.png.

## Suspected files and cause
`AddTransaction.about = ("merchant", "date")` in `apps/ai/kinds/transactions.py`: changing either makes it a different thing. Let the model say what it corrects (an optional argument naming the earlier card), or treat a new purchase that differs from the chat's last waiting one in a single field as a correction, with Keep both as now.

## History
- retest of cycle 1: logged at a273b3f, found with fake model answers
