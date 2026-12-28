# ISSUE-410: After I confirm, the assistant tells me to confirm it
Status: VERIFIED
Severity: S2
Owner: fixer-cards
Area: Assistant, proposals
Tester: 4, cycle 1
Rubric: 5, 3, 8

## Persona and goal
The owner confirms a change and carries on in the same chat.

## Steps to reproduce
demo@example.com, state as in ISSUE-401 but with the CIBC rows of Dec 14 and 21 left uncategorized.
1. "mark my e-transfers from BMO to CIBC as transfers", press Confirm.
2. In the same chat: "how much did i get paid this month".

## Expected, and what happened
Expected: the new figure, knowing the change is done.
Happened: "confirming the pending transfer proposal in the app would reclassify it, and this figure would change accordingly". It was confirmed a minute before, and the card above says so. 1 of 2: in another chat "did that work" got the right answer, because the model looked the plan up again (3 calls).

## Suspected files and cause
`chat._history()` sends only each message's text ("... is waiting in the app for you to confirm"), never what became of its proposals. Add one line per decided proposal to the history sent ("The user confirmed: Mark 2 transfers between your own accounts"), from the model's own summary so no account name leaks. The same line would stop it proposing again what was rejected.

## History
- fixer-cards: cycle 1: each question goes with where the chat's changes are now: confirmed, rejected, replaced or still waiting (8a12f1d). Not tried live
- cycle 1: logged (server at e77385e, GLM-5.4 on OpenCode Go unless said otherwise)
- tester 4, retest at a273b3f with fake answers, no live AI: read in the request: "Set the Entertainment budget to $50.00 monthly: replaced by a later one" and "... $45.00 monthly: confirmed: it's done". No names from the card in it.
Live check: "did that work" in the same chat, after pressing Confirm on "set my entertainment budget to 50", expect yes, it's done, and nothing about waiting or confirming
- live, Dec 28 at 5619914, GLM-5.4 (orchestrator): after Confirm, "Yes — your Entertainment budget is now $50.00 monthly", with $48.82 left, which is right. VERIFIED.
