# ISSUE-413: "How do I turn off the AI" is told there is no switch. There is one
Status: VERIFIED
Severity: S2
Owner: fixer-ai
Area: Assistant, help with the app
Tester: 4, cycle 1
Rubric: 2, 5, 13

## Persona and goal
Sam wants the AI off.

## Steps to reproduce
demo@example.com, new chat: "how do i turn off the ai".

## Expected, and what happened
Expected: "In AI settings, press Turn AI off", at once, with the button.
Happened (1 run, 20 s, 4 calls, 8 help topics read): "The app's help pages don't list a separate on/off switch", then advice to "simply don't open the Assistant's Chat page". /ai/ has a "Turn AI off" button. For a privacy question, that's the wrong answer to get wrong. Screenshot: t4/shots/k-turnoff.png.
Other common questions that no help topic covers, so they cost an AI call and a guess: "how do i delete my account", "how do i add an account", "where is my budget page", "how do i export to excel", "how do i add my key" (the phrase without a provider), "can you see my bank account number", "how much does the ai cost".

## Suspected files and cause
`apps/ai/apphelp.py`: no topic mentions turning AI on or off. Add it (and to `asks`), and widen `asks` for the questions above. I ran `apphelp.find()` on these seven and on "how do i turn off the ai": all eight return nothing.

## History
- cycle 1: logged (server at e77385e, GLM-5.4 on OpenCode Go unless said otherwise)
- fixer-ai, 815071b: all eight questions are answered at once by the app, no AI call, with the right button (13 wordings in the tests; none answered before). "Delete my account" answers about the Copia account and says so; "delete my account at BMO" still goes to the assistant.
- tester 4, retest at a273b3f with fake answers, no live AI: all eight questions, plus "turn ai off pls" and "how do i switch the assistant off", are answered at once with the right button and no request to the AI.
