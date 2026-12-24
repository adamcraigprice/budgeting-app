# ISSUE-901: The browser keeps a copy of a chat, and Back from it shows the question still being sent
Status: READY_FOR_RETEST
Severity: S2
Owner: fixer-phone
Area: Chat page
Tester: fixer 9, found while fixing 308
Rubric: 13, 8

## Persona and goal
The owner asks something on the chat page of a shared computer, then goes Back.

## Steps to reproduce
demo@example.com, any width. /ai/chat/, ask a question, wait for the answer (the URL changes). Read `sessionStorage`, then press Back.

## Expected, and what happened
Expected: nothing about money kept in the browser (pages are `no-store`), and Back shows the page as it is.
Happened: htmx keeps the page's HTML (28 KB) in `htmx-history-cache`, and Back puts it back with the question and the three dots, forever.

## Suspected files and cause
`templates/base.html`, htmx-config: `historyCacheSize` defaults to 10.

## History
- cycle 1: fixed in 547c9e5: htmx keeps no copies, and Back asks the server.
