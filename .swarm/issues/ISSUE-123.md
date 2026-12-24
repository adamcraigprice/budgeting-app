# ISSUE-123: "Can I afford it?" takes half a minute, talks about its own tools, and doesn't mention what's safe to spend
Status: IN_PROGRESS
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
