# ISSUE-930: The assistant can say a card was replaced when it wasn't
Status: VERIFIED
Severity: S2
Owner: fixer-ai
Area: Assistant, proposal cards
Tester: release review for v1.6.1 (docs/issues.md, ISSUE-22)

## Steps
1. "I paid $14.50 cash for lunch", then "no, 16".
2. Confirm the $14.50 card before the second answer arrives.

## Expected, and what happened
Expected: the new card says the $14.50 one is already confirmed, so confirming both would record lunch twice.
Happened: the answer says the $14.50 one was replaced. It stays confirmed, the $16.00 card waits, and nothing on it warns you.
The same mismatch: the turn crosses midnight (the same-day rule stops matching), or a draft is dropped when a waiting turn resumes.

## Suspected cause
`proposals.about_earlier` tells the model during the turn; `replace_earlier` decides again on saving. Nothing compares the two.

## Done when
What the model was told is compared, on saving, with what was replaced. When they differ, a line written in Python says what's true, next to the Confirm button, and says when confirming would count something twice. Nothing is added when they agree. Tests also cover a turn that waited, resumed and corrected a card, and `about_earlier` with another user's chat.

## History
- release review: logged
- fixer-ai, fixed in 1777fcf: each draft remembers the ids of the earlier cards the model was told about (kept through a wait), and saving compares them with what it replaced. When they differ, the new card says above Confirm what's true now: already confirmed (and that this adds a second one, or changes it again), rejected, expired, or still waiting after midnight. It's worked out each time the card shows. A change dropped when a waiting turn resumes gets a line under the answer instead, as there may be no card. 1,537 tests over apps/ai and tests/leak pass; confirmed-in-the-meantime checked in Chromium with `fake_lunch.sh`.
- retest at 1777fcf, Dec 28 (orchestrator): in Chromium at 390 px with fake answers: confirmed meanwhile, the new card says "Already confirmed" and that confirming adds a second one; rejected meanwhile, "It changed nothing"; left alone, no extra line. No page errors. VERIFIED.
