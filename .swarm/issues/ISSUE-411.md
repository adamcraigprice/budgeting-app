# ISSUE-411: The monthly AI limit runs out after about 80 questions, and the message has no way forward
Status: VERIFIED
Severity: S2
Owner: fixer-cards
Area: Assistant, AI activity
Tester: 4, cycle 1
Rubric: 6, 2, 3

## Persona and goal
The owner asks a few things a day. Mid-month, the assistant stops.

## Steps to reproduce
demo@example.com, the default limit (1,000,000 tokens a month).
1. Ask everyday questions on GLM-5.4 until it stops.
2. Ask one more.

## Expected, and what happened
Expected: a default that lasts a month of daily use, a warning on the way, and a button when it's reached.
Happened: it stopped after 83 questions and changes, about $1.40 of use: under 3 a day. One question takes about 12,000 tokens, nearly all of it the same instructions sent again with each call.
- The message is "You've reached your monthly AI limit. Raise it on the AI activity page or wait." No link, no date, and "AI activity" isn't what the tab is called ("Activity"). Same gap as ISSUE-310.
- It isn't mentioned before it happens, nor afterwards on Home or in AI settings: "Your AI On".
- The page counts "997,862 of 1,000,000 tokens used". Sam can't tell if that's a lot or what to type instead.
Good: the question stays in the box, and questions about the app still get answered. Screenshots: t4/shots/cap-0.png, cap-activity.png.

## Suspected files and cause
`routing.DEFAULT_MONTHLY_TOKEN_CAP`, set when small free models did the work. Raising it changes how much a person's paid key may be used by default, so the new number is for the owner. Not for the owner: a "Raise the limit" button on the error (`gateway.py` line 76), the date it resets, a note at 80%, and "about 80 questions" beside the tokens.

## History
- fixer-cards: 83a7bc8: the limit someone new starts with is 3,000,000 tokens (about 250 questions). Migration ai 0015 raises a staff member's row that is exactly 1,000,000; everyone else, and any other number, keeps theirs. Going back leaves the numbers.
- fixer-cards: fixer-cards: building the owner's yes (default limit 3,000,000)
- fixer-cards: cycle 1: Raise the limit button, the reset date, a line from 80%, and the limit in questions on Activity; also on Home and AI settings (39d0e68). The default limit is unchanged, for the owner
- triage: fix the message, the button, the reset date, a note at 80% and "about N questions"; the default limit itself is for the owner (on the decision list), leave it
- cycle 1: logged (server at e77385e, GLM-5.4 on OpenCode Go unless said otherwise)
- tester 4, retest at a273b3f with fake answers, no live AI: at 84%: "room for about 3 more questions" with Raise the limit, on Home, AI settings and Chat. At 100%: "This month's AI limit is used up. It starts over on Jan 1, 2027." with the button, the question kept in the box, help still answered. Activity counts in questions. Screenshots t4/shots/r411-1280.png, r411-390.png.
- owner's answer, Dec 25: yes. The default is three times higher: 3,000,000 tokens a month
- retest at 83a7bc8 (orchestrator), upgrade from v1.5 on Postgres: a staff member's 1,000,000 becomes 3,000,000; their own 500,000 and a friend's 1,000,000 stay; v1.5 still works on the new schema. VERIFIED.
