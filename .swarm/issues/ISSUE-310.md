# ISSUE-310: When my AI key is refused, the assistant tells me to go to AI settings but gives no way there
Status: OPEN
Severity: S2
Owner: fixer-ai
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
- cycle 1: logged
