# ISSUE-404: Every help answer from the AI ends in a block of raw code, and up to 15 buttons
Status: VERIFIED
Severity: S1
Owner: fixer-cards
Area: Assistant, help with the app
Tester: 4, cycle 1
Rubric: 3, 11, 2

## Persona and goal
Sam asks how to do something in the app.

## Steps to reproduce
demo@example.com, new chat each time. Any app question that the AI answers rather than the app itself:
"how do i turn off the ai", "how do i add my key", "how do i add my wife to this", "how do i move from groq to opencode go and will my budgets still be there", "i'm paying 20 bucks a month for the ai where do i see that", "delete the tim hortons from yesterday".

## Expected, and what happened
Expected: "Looked at: App help: AI keys" and one or two buttons that fit the answer.
Happened: 6 of 6. The small print reads "Looked at: {'label': 'App help: AI keys', 'links': [{'label': 'Add an AI key', 'url': '/ai/keys/new/'}, {'label': 'Open AI settings', 'url': '/ai/'}]}". For "how do i turn off the ai" that is 14 lines of it, under 15 buttons in 8 rows, with "Open AI settings" three times, next to "Two-factor authentication" and "Import a statement". Screenshots: t4/shots/k-turnoff.png, k-delete.png.
Answers the app gives by itself ("turn on 2fa") are fine.

## Suspected files and cause
`templates/ai/partials/chat_panel.html`, the "Looked at" line: `{% if used.url %}...{% else %}{{ used }}{% endif %}` prints the whole dict for help labels, which have `links` and no `url`. Print `used.label` when there is one. Buttons: collect the links of all topics, drop repeats, and show two or three at most, from the topic that was asked about. The model reads up to 8 topics hunting for an answer, which is ISSUE-413's cause too.

## History
- fixer-cards: cycle 1: 'Looked at: App help', buttons of one topic only, at most 3 (924b09d)
- cycle 1: logged (server at e77385e, GLM-5.4 on OpenCode Go unless said otherwise)
- tester 4, retest at a273b3f with fake answers, no live AI: eight help topics read at once: "Looked at: App help" and two buttons; one topic: "App help: AI keys" and two buttons. No raw code anywhere, page and panel, 390 and 1280.
