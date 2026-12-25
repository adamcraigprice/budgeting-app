# ISSUE-420: After my first question the page still says "Chat", with no New chat button and my chat missing from the list
Status: VERIFIED
Severity: S3
Owner: fixer-cards
Area: Chat page
Tester: 4, cycle 1
Rubric: 2, 11, 8

## Persona and goal
The owner asks something on the Assistant page, then wants to start another.

## Steps to reproduce
demo@example.com, 1280 wide: /ai/chat/, ask "how much did i spend this month".

## Expected, and what happened
Expected: as after a reload: the chat's title, New chat, and the chat in "Your chats".
Happened: the address changes to the new chat, but the heading stays "Chat" with the introduction under it, "Your chats" doesn't list it, and there's no New chat button anywhere. After several questions the introduction and the blue note still take the top of the page. "6 proposals waiting" doesn't update either. A reload puts it all right. Screenshots: t4/shots/q1-3.png (before), k-cutoff.png (what a reload gives).

## Suspected files and cause
`_chat_response()` in `apps/ai/views.py` returns only `chat_panel.html` and pushes the URL. Send the header and the list along as out-of-band swaps when the request started the chat.

## History
- fixer-cards: cycle 1: the title, New chat, Your chats, the note and the count of proposals waiting come with each answer (a273b3f)
- cycle 1: logged (server at e77385e, GLM-5.4 on OpenCode Go unless said otherwise)
- tester 4, retest at a273b3f with fake answers, no live AI: after the first question, with no reload: the title, New chat, the chat in the list, the introduction gone and the waiting count up by one, at 390 and 1280.
