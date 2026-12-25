# ISSUE-421: I corrected the amount, and now there are two cards: confirm both and lunch is recorded twice
Status: VERIFIED
Severity: S2
Owner: fixer-cards
Area: Assistant, proposals
Tester: 4, cycle 1
Rubric: 8, 4, 2

## Persona and goal
The owner types a purchase, gets the amount wrong and corrects it in the next message.

## Steps to reproduce
demo@example.com, 1280 wide, light, /ai/chat/, one chat:
1. "i spent 14.50 on lunch with my credit card"
2. "no, 16"
3. Reload the chat, or open Proposals. Press Confirm on both cards.

## Expected, and what happened
Expected: the new card takes the place of the old one, which says "Replaced by the change below" and can't be confirmed.
Happened (1 of 1): the answer is right, "I've proposed $16.00 instead of $14.50", but the $14.50 card above it still says "Waiting for you" with a working Confirm. Both are listed on Proposals and counted in "proposals waiting". Confirming both recorded two lunches, $14.50 and $16.00, with no warning. The old card keeps its Confirm for 7 days, and it's the first one a person meets when they scroll or open Proposals. S2 because it takes a second press; the result is a wrong total.
Screenshots: t4/shots/corr-both.png, corr-double.png, corr-double-list.png.

## Suspected files and cause
Nothing in `apps/ai/proposals.py` withdraws an earlier proposal: `waiting()` returns every pending one until it's confirmed, rejected or 7 days old, and docs/decisions.md 2026-10-25 "AI proposals" doesn't cover a correction. Smallest fix in Python: when a chat already has a pending proposal of the same kind for the same thing (same merchant and date, same category's budget, same label) and a new one arrives, close the older one with a link to the new. At the least, warn on Confirm when an equal one was just confirmed. The statuses are pending, confirmed, rejected and expired: closing it as rejected, with a note, needs no migration.

## History
- fixer-cards: cycle 1: a later proposal about the same thing (same place and day, same category's budget, same bill...) in the chat replaces the waiting one; 'Keep both' / 'Keep this one too' bring it back; confirming the old one from an old tab is refused (c289331)
- cycle 1: logged (server at e77385e, GLM-5.4 on OpenCode Go unless said otherwise)
- tester 4, retest at a273b3f with fake answers, no live AI: corrected twice ($14.50, $16.00, $17.00): one card can be confirmed. Confirm in an old tab: "A later change in the chat took this one's place, so nothing changed". Double click, then the same card in a second tab: one lunch recorded, "already confirmed this". Corrected after confirming: the new card warns "already has Lunch for $17.00 on this day. Confirming adds a second one". Two coffees at one shop: Keep both brings back the first. No single press recorded anything twice. Two neighbours logged: ISSUE-801 and ISSUE-802.
