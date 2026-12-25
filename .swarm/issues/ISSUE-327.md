# ISSUE-327: A key cut short while copying is blamed on its characters
Status: VERIFIED
Severity: S3
Owner: fixer-ai
Area: AI settings, key form
Tester: 3, cycle 1
Rubric: 3, 6

## Persona and goal
The owner copies only part of the key.

## Steps to reproduce
demo@example.com. /ai/keys/new/groq/, type `gsk_abc123`, Connect.

## Expected, and what happened
Expected: "That looks too short. Copy the whole key and paste it again."
Happened: "Paste the key exactly as the provider shows it: letters, digits, dashes and underscores." The key has only those; what's wrong is that it's under 20 characters.

## Suspected files and cause
`apps/ai/forms.py` `key_format`: one pattern checks characters and length with one message.

## History
- cycle 1: logged
- fixer-ai, 76ce6e2: "That looks too short. Copy the whole key and paste it again." on both key forms; the characters message only for wrong characters.

## Retest notes
- tester 3, retest on 09f0f74: gsk_abc123: 'That looks too short. Copy the whole key and paste it again.'
