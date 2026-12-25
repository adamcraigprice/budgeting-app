# ISSUE-123: "Can I afford it?" takes half a minute, talks about its own tools, and doesn't mention what's safe to spend
Status: VERIFIED
Severity: S2
Owner: fixer-ai
Area: Assistant
Tester: 1, cycle 1
Rubric: 5, 9, 3, 4

## Persona and goal
The owner, in a shop: "Can I afford a $300 jacket this week?"

## Steps to reproduce
1. demo@example.com, AI on (OpenCode Go, GLM-5.4), /ai/chat/, new chat: "Can I afford a $300 jacket this week?"
2. In another new chat: "Can I afford $150 shoes this weekend?"

## Expected, and what happened
Expected: yes, no or "yes, but" in a sentence, in a few seconds, tied to the number on Home (safe to spend today is $0.00).
Happened (2 of 2): 38.5 s and 29.0 s (other questions took 8 to 10 s).
- Both explain the app's insides: "I couldn't model the jacket itself: the what-if tool only covers purchases from 2027-01-01 to 2027-06-30", "the app only accepts scenario dates from 2027-01-01, so I ran it dated Jan 1, 2027".
- Neither mentions safe to spend today. The shoes answer says "yes ... well within reach" while Home says $0.00, so the app gives two answers to the same question.
- ISO dates ("to about 2027-02-24") and "-$273.40"; the jacket answer is about 200 words.
Screenshots: t1/shots/j5ai-1.png, t1/shots/j5af-0.png.

## Suspected files and cause
The question is routed to the scenario tool, which refuses the current month, so it's retried ("Looked at: Scenario, 3 months; Runway; Scenario, 3 months"). `apps/ai/chat.py` / `apps/ai/toolsets.py`: use the budgets tool (safe to spend) first for "can I afford" now, and let the scenario tool take a purchase this month.

## History
- cycle 1: logged
- fixer-ai, 1ac8b46: new read tool get_safe_to_spend gives Home's own figure, what's left in budgets, goals, cash and the bills before the next pay, with the answer to a price first. Live, before: '$300 jacket' 38.5 s and '$150 shoes' 29.0 s, neither with safe to spend. After: jacket 3 of 3 right in 7.3 to 8.5 s, shoes 3 of 3 in 7.4 to 10.6 s, 'what can I safely spend this week' 3 of 3 in 7.2 to 10.4 s.
- cycle 1 retest: live, 2 of 2: 7.7 s and 8.2 s, the answer first (no, not within this month's budgets), with Home's $0.00 safe to spend; the arithmetic is right and nothing about its tools or 2027 dates (tester 1, 689c8fc)

## Also seen
- tester 4, cycle 1 (1280, light): "can i afford a $400 jacket": 25.7 s, 5 calls, $0.03; it says the app only takes dates from 2027-01-01, so it used Jan 1 rather than today. "can i afford a 1500 trip to mexico in feb": 16.2 s, "it's tight", never yes or no. Both needed the safe-to-spend figure that no tool gives (ISSUE-402).
