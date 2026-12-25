# ISSUE-414: "Everything sent is listed on the Activity page" isn't true: it lists times and token counts
Status: VERIFIED
Severity: S2
Owner: fixer-cards
Area: AI activity, privacy
Tester: 4, cycle 1
Rubric: 13, 3

## Persona and goal
Sam asks "is my data private" and follows the button "See what was sent".

## Steps to reproduce
demo@example.com: "is my data private", then press "See what was sent".

## Expected, and what happened
Expected: something a person can check: for each question, what kinds of things went out ("Spending for December, your question"), or wording that doesn't promise it.
Happened: a table of "Dec 24, 12:02 / Chat answers / GLM-5.4 (OpenCode Go) / Answered / 3,532", one line per call, two to five per question, with nothing to tell which question it was. Nothing on the page shows what was sent. The answer also says "Everything sent is listed on the Activity page", and the AI repeats it: "so you can check what it has seen".
The same answer covers only the AI. It leaves out what the AI settings page does say, that the person running the app could technically read the data. Screenshot: t4/shots/look-activity.png.

## Suspected files and cause
`apps/ai/apphelp.py` topic `ai_privacy` (text and link label) and `templates/ai/activity.html`. The log keeps no text on purpose, so the simplest true fix is the wording ("Every request is listed on the Activity page"). Better: show one row per question, with the "Looked at" labels already saved on the answer.

## History
- fixer-cards: cycle 1: Activity lists the last ten questions with what each answer looked at; the privacy answer's words and button match it, and it names the person who runs the app (ce9d8be)
- cycle 1: logged (server at e77385e, GLM-5.4 on OpenCode Go unless said otherwise)
- tester 4, retest at a273b3f with fake answers, no live AI: Activity lists each question with what it looked at. The answer's buttons are "See every request" and "Read the privacy note", which names the person who runs the app.
