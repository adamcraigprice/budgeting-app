# ISSUE-801: I corrected the day, or the shop, and both cards are still waiting
Status: VERIFIED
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
- tester 4, second retest at 0ea0023 with fake answers, no live AI: corrections of the amount, the day, then the shop leave one card to confirm; the older ones say "Replaced by the change below". Confirm in an old tab records nothing and says why. "Coffee 5" then "Parking 5" replaces Coffee, and the Parking card says "In place of: Add Coffee ... $5.00" with Keep both (page and panel, 390 and 1280). In every case tried, one press recorded each thing once. The leftover the fixer named still holds: changing amount and place together leaves two cards.
- fixer-cards: retest of cycle 1: a purchase with the same amount or the same place as a waiting one replaces it, whatever the day (7eab565). 'Exactly one field differs' missed this ticket's third step (shop and day both changed) and a day the model drops while the amount is corrected. A correction of both amount and place in one message still leaves two cards
- retest of cycle 1: logged at a273b3f, found with fake model answers
