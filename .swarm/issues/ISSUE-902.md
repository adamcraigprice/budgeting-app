# ISSUE-902: Chats in my data download say "{goal-kqmzrtwp}" where the app shows the goal's name
Status: VERIFIED
Severity: S3
Owner: fixer-ai
Area: Your data, chats
Tester: orchestrator, found while reviewing a07992d (ISSUE-407)
Rubric: 4

## Persona and goal
The owner downloads their data and reads an old chat in the spreadsheet.

## Steps to reproduce
Ask about goals (a fake answer with a stand-in will do), then Settings, Your data, Download my data, and open the chat messages file.

## Expected, and what happened
Expected: the same text as on the chat page, with the names in it. The file is the owner's own and already holds those names.
Happened (read in the code, not tried): `apps/users/export.py` writes `ChatMessage.content` as stored, so the stand-ins show.

## Suspected files and cause
`export.py` `model_rows()` writes every stored field. Use `ChatMessage.shown` for that one column; check the summaries and check-ins too if they can hold a stand-in.

## History
- cycle 1: logged
- fixer-ai, 0d12f5b: the chat file uses the same text as the page, names in; another user's stand-in never resolves. Check-ins and summaries can't hold a stand-in.
- tester 4, retest at a273b3f with fake answers, no live AI: downloaded: chat_messages.csv has the goals' names and no stand-in. The record of what was sent keeps them, as it should.
