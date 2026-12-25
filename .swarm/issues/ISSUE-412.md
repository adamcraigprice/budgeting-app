# ISSUE-412: One small change makes a card two screens tall, with Confirm at the very bottom
Status: VERIFIED
Severity: S2
Owner: fixer-cards
Area: Assistant, proposal cards
Tester: 4, cycle 1
Rubric: 1, 2, 11

## Persona and goal
The owner types "my rent is going up to 820 in january" and wants to press Confirm.

## Steps to reproduce
demo@example.com, 1280 x 900, light. Any of:
"my rent is going up to 820 in january", "set a 60 a month budget for personal care", "i cancelled spotify", or "set my entertainment budget to 50" in the panel on Budgets.

## Expected, and what happened
Expected: what changes, the one number that matters, Confirm. The rest folded away.
Happened, 5 of 5 changes to the plan or a budget: the card is about 1,300 px tall and Confirm is some 1,700 px below the question. The first thing shown is "Projected savings a month: -$962.05 now, -$1,713.72 with this change (average, Dec 2026 to Nov 2027)" and an open 12-row table of months that all say "-$820.00". What is really being confirmed, "Add the expense Rent: $820.00 monthly", comes after it. The AI's text above the card explains the same figures a third time.
In the panel the answer opens scrolled to its end: Confirm is in view, what it confirms isn't.
Smaller things on every card: Tweak sits apart from Confirm and Reject, against the note above it; "Saves: Nothing: the budget is $28.00 a month above recent spending" is hard to read; the small print says "Looked at: Proposed a change".
Screenshots: t4/shots/ch-2.png, dock-card.png.

## Suspected files and cause
`templates/ai/partials/proposal_bundle.html` puts `proposal_effect.html` (table open) above the items; the cards already fold "Payments by month", so do the same with this table and put the change first. `static/js/dock.js` `settled()` scrolls to the end: scroll to the start of the new answer. Leave "Proposed a change" out of "Looked at" (`PROPOSAL_LABEL`).

## History
- fixer-cards: cycle 1: the change, one number, then Confirm/Tweak/Reject in a row; the rest under Details; $ and dates as on the pages (c289331). The panel opening at the answer's start came with f796469
- cycle 1: logged (server at e77385e, GLM-5.4 on OpenCode Go unless said otherwise)
- tester 4, retest at a273b3f with fake answers, no live AI: the rent card is 208 px tall (about 1,300 before), with Confirm in view when the answer arrives, on the page and in the panel, 390 and 1280. The months are under Details. Screenshot t4/shots/r412-1280.png.
