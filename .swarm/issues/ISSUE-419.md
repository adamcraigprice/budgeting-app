# ISSUE-419: "Not financial advice" is repeated under answers that have nothing to do with investing
Status: VERIFIED
Severity: S3
Owner: fixer-cards
Area: Assistant
Tester: 4, cycle 1
Rubric: 3, 11

## Persona and goal
The owner asks what they owe.

## Steps to reproduce
demo@example.com: "how much do i owe", "how much is in my bmo account", "how do i add my wife to this", "how long will my money last".

## Expected, and what happened
Expected: the note once on the page, and under answers about investing.
Happened: 10 of 97 answers carry the full two-sentence note, and 7 of those have nothing to do with investing: five only because "TFSA" is in a list of accounts, and two because of the word "share" ("how much can i spend today", "how do i add my wife to this"). It is then on the page two or three times: at the top of a new chat, or at the bottom of an open one, and again under the answer. Screenshots: t4/shots/k-owe.png, k-bmo.png.

## Suspected files and cause
`chat.INVESTING` matches any mention of TFSA, FHSA, RRSP, holdings and so on in the answer. Show it when the question is about investing or an investing tool was used. The standing note already covers the rest.

## History
- fixer-cards: cycle 1: only when the question is about investing, an investing tool was used or the answer names something to invest in (bdcff9e)
- cycle 1: logged (server at e77385e, GLM-5.4 on OpenCode Go unless said otherwise)
- tester 4, retest at a273b3f with fake answers, no live AI: no note under "how much do i owe", "how much can i spend today", "how do i add my wife to this" or the cash lunch; still there for a TFSA or ETF question.
