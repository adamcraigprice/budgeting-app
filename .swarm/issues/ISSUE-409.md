# ISSUE-409: Answers say "2027-02-23", "1484.81" and "$-1170.36", and once "$3,73.74"
Status: IN_PROGRESS
Severity: S2
Owner: fixer-ai
Area: Assistant, all answers
Tester: 4, cycle 1
Rubric: 3, 4

## Persona and goal
Sam reads an answer.

## Steps to reproduce
demo@example.com, any question. The clearest: "how long will my money last", "why am i always broke", "how much do i owe", "How am I doing this month?" (the button on Home).

## Expected, and what happened
Expected: $1,234.56 and "Feb 23" everywhere, as on the pages.
Happened, counted over 97 answers: 38 have ISO dates, 30 have amounts with no $, 19 have thousands with no comma. It changes from run to run. Examples: "Liquid savings: 2616.54 CAD (cash less credit cards owed: 3242.66 minus 626.12)", "running out around 2027-02-23", "a deficit: $-1170.36", "In: 825.00 · Out: 2090.51 · Net: -1265.51", "last charged 2026-12-15".
Reformatting by hand also breaks a number: "$3,73.74 USD" for $373.74 (1 of 97), under which the app warned "Check these in the app: 73.74 didn't come from the app's numbers", which helps nobody. Screenshot: t4/shots/k-owe.png.

## Suspected files and cause
The tools send "1484.81" and "2026-12-24", and the prompt says to write numbers "the same way" and "Dates are ISO". Send text that is ready to show ("$1,484.81", "Dec 24, 2026") from `prompt_data._money()` and the date fields, keep ISO only for tool arguments, and drop the ISO line from the prompt. `_numbers()` already ignores $ and commas. Tidying dates and amounts when the answer is shown (`chat_text`) would catch the rest. The check-in's text has it too ("projected at $2260.96").

## History
- cycle 1: logged (server at e77385e, GLM-5.4 on OpenCode Go unless said otherwise)
- tester 4: 1ac8b46 says amounts now reach the assistant as the app writes them and dates in an answer are put in words, which may settle most of this. Not checked: my server was still at e77385e. The check-in's text is a separate path.
