# ISSUE-802: I pressed "Keep both" for two coffees; correcting the second one took the first away too
Status: READY_FOR_RETEST
Severity: S2
Owner: fixer-cards
Area: Assistant, proposals
Tester: 4, retest
Rubric: 8

## Persona and goal
The owner bought two coffees at one shop on one day.

## Steps to reproduce
demo@example.com, one chat, AI answers faked:
1. "coffee 4 on my credit card" (Starbucks, $4.00)
2. "another coffee there, 6" ($6.00), then press Keep both
3. "the second one was 7" ($7.00)

## Expected, and what happened
Expected: $4.00 and $7.00 waiting.
Happened: both the $4.00 and the $6.00 are marked Replaced, and only $7.00 waits. The new card says "In place of" the $6.00 one and doesn't mention the $4.00. Its Keep both brings back the $6.00, not the $4.00. After Confirm, one coffee is recorded and $4.00 is missing unless the person scrolls up and presses "Keep this one too". Screenshot: t4/shots/r421-keep-corr.png.

## Suspected files and cause
`proposals.replace_earlier()` closes every waiting proposal about the same thing. Replace only the latest one, or leave alone those the person chose to keep.

## History
- fixer-cards: retest of cycle 1: only the likeliest waiting card is replaced, never one brought back with Keep both; the new card names those too (7eab565). Correcting the kept one leaves it waiting beside the new card, which says 'You also kept'
- retest of cycle 1: logged at a273b3f, found with fake model answers
