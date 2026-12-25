# ISSUE-310: When my AI key is refused, the assistant tells me to go to AI settings but gives no way there
Status: VERIFIED
Severity: S2
Owner: fixer-cards
Area: Assistant sheet, Home's ask box
Tester: 3, cycle 1
Rubric: 2, 5, 6

## Persona and goal
The key has expired. The owner asks something.

## Steps to reproduce
demo@example.com, 390 x 844 phone, light, with `key` in t3/ai_fail.
1. Open the assistant and ask anything.
2. Ask again. Close the sheet, open it again, then go to Home.

## Expected, and what happened
Expected: the message carries a "Replace the key" button, and Home's ask box says the AI can't answer until then.
Happened: "OpenCode Go refused your key. Replace it in AI settings." and then "Add a working key in AI settings to use AI." are plain text with no link. The only link in the sheet is "Open full page". Reopened, the sheet offers example questions as if all is well, and so does Home. AI settings itself explains the problem well. Screenshots: t3/shots/j6g-key.png, j6j-0.png, j6j-home.png.

## Suspected files and cause
The messages come from `apps/ai/gateway.py` as text. The chat's error partial could add the link when the error is about the key, and the ask boxes could check that the active key's status is `connected`.

## History
- fixer-cards: cycle 1: a refused key is said with Replace the key on the chat error, the empty chat, the panel and Home's ask box, whose examples are hidden until then (39d0e68)
- cycle 1: logged

## Also seen
- tester 4, cycle 1 (1280, light): the monthly limit message has the same gap: "Raise it on the AI activity page or wait", with no link (t4/shots/cap-0.png). See ISSUE-411.
- tester 4, cycle 1 (1280, light): after one refused call the key is marked as not working, and only AI settings says so. Home's "Needs you" doesn't mention it, and the ask box, "Why?" buttons and suggestions stay as if all were well (t4/shots/deadkey-home.png, key-ai.png). "Replace key" on AI settings then works well.

## Retest notes
- tester 3, retest on 09f0f74: on a273b3f. Key refused: the sheet, the reopened sheet and Home's ask box say 'OpenCode Go refused your key, so the AI can't answer until you replace it' with Replace the key, which opens that key's form. Limit used up: the same places say when it starts over, with Raise the limit, which opens Activity at the limit field. The question is kept. t3/shots/rhm.png, rim.png.
