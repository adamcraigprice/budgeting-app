# ISSUE-415: A simple question gets a paragraph, and one in five takes over 20 seconds
Status: VERIFIED
Severity: S2
Owner: fixer-ai
Area: Assistant, all answers
Tester: 4, cycle 1
Rubric: 5, 9, 3

## Persona and goal
The owner on a laptop, wanting one number.

## Steps to reproduce
demo@example.com, new chat each time: "how much do i owe", "whats my net worth", "how long will my money last", "why is dining so high", and the "Why is Groceries over budget this month?" button on Home.

## Expected, and what happened
Expected: the answer in the first sentence, two or three sentences in all, in under 10 s.
Happened, over 97 answers: median 89 words, one in ten over 167, the longest 239. Over 62 timed questions on GLM-5.4: median 12.4 s, 14 took more than 20 s, the slowest 61 s, 2.9 calls each.
- "how much do i owe": $626.12, then the balance of every other account.
- "how long will my money last": the answer, then 5 more figures and "(cash less credit cards owed: 3242.66 minus 626.12)".
- "why is dining so high": 41 s, about 170 words. The button for the same: 38 s, about 230 words, 7 look-ups.
- "Why is Groceries over budget this month?" (the button on Home and on Budgets): about 30 s, 2 of 2, to explain an overspend of $0.64, trip by trip or week by week.
- "i spent 14.50 on lunch with my credit card", with only one card: 17 s and 4 calls to make a card that was right.
- Nearly every answer ends with an offer ("Want me to propose...?").
"Can I afford" is ISSUE-123.

## Suspected files and cause
`SYSTEM_PROMPT` says "Be brief and plain" once, after 20 lines asking for extra figures ("give X first, then the no-income figure", "say the average doesn't count that amount"). Put a hard limit first (answer in one sentence; at most three unless they ask for more; no offers unless asked). Speed: for "why is <category> high/over", one tool with this month, last month, the budget and the top merchants would replace 4 or 5 calls.

## History
- cycle 1: logged (server at e77385e, GLM-5.4 on OpenCode Go unless said otherwise)
- fixer-ai, a07992d and b9a5d7d: the length rule comes first, the prompt is 2,863 characters (3,237 before), and one look-up answers most questions. Live, one run each: "how much do i owe" 4 s, "how long will my money last" 7.5 s (one look-up), "why is dining so high" 10.5 s (41 s before), the Groceries button 9.4 s (30 s before). A "why" question still gets five or six lines.
- tester 4, retest at a273b3f with fake answers, no live AI: the length rule comes first in the prompt, and the tools' ready answers are one or two sentences. How long the answers turn out is up to the model.
Live check: "how much do i owe", expect $626.12 on the credit card, in three sentences at most, under 10 s
- live, Dec 28 at 5619914, GLM-5.4 (orchestrator): "You owe $626.12, all of it on your credit card." One sentence, 4.9 s. The nine reading questions took 4.9 to 13.9 s, half under 9.4 s. VERIFIED.
