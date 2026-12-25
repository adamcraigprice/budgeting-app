# ISSUE-309: A question asked with no connection just comes back, with no reason
Status: VERIFIED
Severity: S2
Owner: fixer-ai
Area: Chat, assistant sheet
Tester: 3, cycle 1
Rubric: 8, 9, 3

## Persona and goal
The owner asks something as the bus enters a tunnel.

## Steps to reproduce
demo@example.com, 390 x 844 phone, light.
1. Open the assistant, turn the connection off, type a question, tap Ask.

## Expected, and what happened
Expected: "No connection. Your question is still here: try again."
Happened: the dots show briefly, then vanish. The question is back in the box and nothing says why, so it looks as if the tap did nothing. An empty gap stays above the example questions. Failures at the AI provider are explained well; only a failed connection is silent. Screenshot: t3/shots/j6g-offline.png.

## Suspected files and cause
`static/js/chat.js`: the `htmx:afterRequest` handler puts the question back on failure but shows no message.

## History
- cycle 1: logged

## Also seen
- tester 4, cycle 1 (1280, light): on a laptop too, on the full chat page and in the panel, 4 of 4: with the connection dropped or a 500 from the server, the dots vanish and the question goes back in the box, with no message (t4/shots/err-abort-full.png, err-500-panel.png). `static/js/dock.js` `failed()` only covers the panel's first load.
- fixer-ai, c33dd18: "No connection. Your question is still here: try again in a moment." (or "Something went wrong." for a server error), announced, above the box, no empty gap. Checked in Chromium at 1280 and 390 with the request dropped and with a 500; there's no JavaScript test runner here, so no automated test.

## Retest notes
- tester 3, retest on 09f0f74: offline and with a 500 in the sheet at 390: the reason shows above the box, the question stays, and sending it again works. t3/shots/r9m.png.
