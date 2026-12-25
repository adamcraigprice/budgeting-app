# ISSUE-307: The assistant sheet on a phone leaves a third of the screen for the answer
Status: VERIFIED
Severity: S2
Owner: fixer-phone
Area: Assistant sheet, Chat page
Tester: 3, cycle 1
Rubric: 10, 5, 2

## Persona and goal
The owner asks one thing on the way to work and reads the answer.

## Steps to reproduce
demo@example.com, 390 x 844 phone, light.
1. On Home, tap Assistant, type a question, tap Ask. Read the answer.
2. Tap the box again to follow up. A phone keyboard takes about the bottom 300 px.
3. Open the full page (/ai/chat/).

## Expected, and what happened
Expected: mostly the answer, with a small question box at the bottom that rides above the keyboard.
Happened: about 250 of 844 px show the answer, and its start is scrolled out of view. A four-line box, the help text, the model line and the disclaimer take the rest. Ask sits at 629 to 669 px, where the keyboard would be. The sheet itself doesn't scroll and Enter makes a new line, so there is no way to send without closing the keyboard (worked out from the sizes; there's no real keyboard here). On the full page the box starts at 945 px and Ask is at 1,137 px, below the fold. Screenshots: t3/shots/j1f-1.png, j1f-4f.png.

## Suspected files and cause
`static/css/app.css` `.dock` (fixed, inset 0, no scrolling) and `.dock .chat-log` (`flex: 1 1 10rem`). A one-line box that grows, with Ask beside it, the notes folded after the first question, and the sheet sized with `dvh` or `interactive-widget=resizes-content` would do it.

## History
- cycle 1: logged
- cycle 1: fixed in f796469. One-line question box that grows, Ask beside it, notes folded once there's a chat, a new answer opens at its start, the sheet follows visualViewport so it stays above the keyboard (checked with a simulated 300 px keyboard; needs a real phone). Chat page: the box stays in view at the bottom. At 390 x 844 the answer has 620 px (was 297).

## Retest notes
- tester 3, retest on 09f0f74: 390x844 and 360x740 with 300 px taken away for a keyboard (visual viewport and a really shorter window): box and Ask stay right above it, also with a 5-line question; without it the answer has 620 px and opens at its start. A real phone's keyboard wasn't available. t3/shots/r7m.png.
