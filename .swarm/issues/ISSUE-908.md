# ISSUE-908: A goal name typed on a proposal card reaches the AI
Status: VERIFIED
Severity: S1
Owner: fixer-ai
Area: Assistant, proposal cards
Tester: release review for v1.6 (read in the code at b77e1c5)

## What happens and where
`AddGoal` has no `model_summary` (`apps/ai/kinds/goals.py:76`), so after Adjust `tweak()` stores the full summary as `told` (`proposals.py:507`) and `what_became` puts it in the next prompt. `told` also skips the scanner: a label with an email address in it gets every later question in the chat blocked.

## Expected
A name-free summary for a new goal; `told` falls back to the kind's label when the scanner flags it; a leak test for `what_became` that covers every kind after an adjust.

## History
- release review: logged
- fixer-ai, real: a goal renamed on its card reached the next question's prompt (leak test failed for add_goal, for the name and for an email address). A new goal is now told as its amount and date; what the scanner flags is told as the kind of change, also for cards saved before. New leak test runs all kinds through propose, adjust and what_became and fails when a kind has no call in it. Found on the way and fixed in its own commit: Adjust on a proposed category rename was a server error.
- numbered ISSUE-901 at first, by mistake: commit 008e036 and caa25a8 call it that
- retest at febbe0d (orchestrator): a goal renamed on its card to a made-up name with a person in it; what the AI is told says only "Add a goal: $2,000.00 by Aug 31, 2027". VERIFIED.
