# ISSUE-926: After "no, 16" the assistant says the $14.50 card is still waiting and should be rejected
Status: VERIFIED
Severity: S2
Owner: fixer-ai
Area: Assistant, proposal cards
Tester: orchestrator, live check on Dec 28 (GLM-5.4 on OpenCode Go, 5619914)

## Steps
1. New chat: "I paid $14.50 cash for lunch".
2. "no, 16".

## Expected, and what happened
Expected: one card waiting, for $16.00, and an answer that says it takes the $14.50 one's place.
Happened: the cards are right ($14.50 "Replaced by the change below"), but the answer says "The earlier $14.50 proposal is still waiting too, so reject it on its card."

## Suspected cause
The model is told the opposite of what happens. `what_became` (`apps/ai/proposals.py`) lists the first as "still waiting for the user to confirm", and `replace_earlier` runs in `proposals.save`, after the answer is written, so the propose tool's result (`_propose` in `apps/ai/chat.py`) never says the new card takes the old one's place. "no, 56" on a bill came out right by luck.

## Done when
The tool's result says which waiting change it will replace (as the model was told it, never a name on the card), and also when the user kept the earlier one, using the same matching as `replace_earlier`, so the two can't disagree.

## History
- live check: logged
- fixer-ai, fixed: the propose tool's result has an "earlier" sentence when it matters, e.g. 'This takes the place of the earlier “Add “Lunch”: $14.50 spent on Oct 24, 2026”, which stops waiting by itself: say so.' and/or 'The user kept “…”, so that waits as well.'; nothing is added otherwise. One matcher (_corrected) decides it for the tool's result and for what saving does, one card at a time through a turn, and every correction test now checks that the two agree. Cards are named as the model was told them, adjusted or not, or by kind when the scanner flags them (leak test for every kind, adjusted and kept). To try live: "I paid $14.50 cash for lunch", then "no, 16".
- live retest at 829a77a, Dec 28, GLM-5.4 (orchestrator): after "no, 16" the answer says "I've replaced the $14.50 proposal with a new one: $16.00", and one card waits. VERIFIED.
