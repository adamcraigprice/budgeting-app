# ISSUE-506: The assistant compared my food spending with "November's $333.41 for the same stretch", but that's all of November
Status: VERIFIED
Severity: S3
Area: Assistant
Tester: 1, cycle 1
Owner: fixer-ai
Rubric: 4, 5

## Persona and goal
The owner asks how much they spent on food, on Dec 24.

## Steps to reproduce
1. demo@example.com, AI on (OpenCode Go, GLM-5.4), new chat: "How much did I spend on food this month?"

## Expected, and what happened
Expected: "$308.37 by this day in November", or "$333.41 in all of November".
Happened: "a bit above your usual month of $448.19 (an average of 3 months) but higher than November's $333.41 for the same stretch." $333.41 is the whole month ($220.71 + $112.70); by Nov 24 it was $308.37. Seen in 1 of 2 live answers: the other, about groceries and dining together, said "By this day last month you'd spent $308.37", which is right. Not tried more often, to save AI budget. The total itself is right in both. Screenshots: t1/shots/a19-0.png (wrong), t1/shots/a19-1.png (right).

## Suspected files and cause
The tool's data is right: `apps/ai/prompt_data.py` `_against_other_months()` sends `month_before_cad` and `month_before_by_this_day_cad` side by side, and the model mixed them up. While a month is still going, sending only the by-this-day figure, or a ready sentence, leaves nothing to mix up.

## History
- cycle 1 retest: logged
- fixer-ai, 32ff66a: while a month is going, the comparison is one finished sentence ("By this day in November: $308.37. A whole month is usually $448.19 …"); November's whole total is no longer sent beside it. Tested with fakes, not live.
- tester 4, retest at a273b3f with fake answers, no live AI: the comparison is one sentence, "By this day in November: $308.37. A whole month is usually $448.19 (the average of the last 3).", both right against the database, and November's whole total is no longer sent with it.
- cycle 1 retest 2: read the tool's data, no live AI: the food question carries one sentence, 'By this day in November: $308.37. A whole month is usually $448.19 (the average of the last 3).', and November's $333.41 isn't in it. Not asked live (tester 1, 9528242)
