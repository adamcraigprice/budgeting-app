# ISSUE-120: I searched "opencode" and got a form set to Groq, with Cloudflare instructions under the key
Status: VERIFIED
Severity: S3
Owner: fixer-ai
Area: Connect your AI
Tester: 1, cycle 1
Rubric: 6, 3, 1

## Persona and goal
Sam knows one thing: "I pay for OpenCode Go and I have a key".

## Steps to reproduce
1. As a user with no AI key, 1280 wide: Ctrl K, type "opencode", press "Add an AI key".
2. Paste a key and press "Connect and use it" without touching the dropdown.
3. Pick OpenCode Go, type a key that's cut short (under 20 characters), press "Connect and use it".

## Expected, and what happened
Expected: OpenCode Go already picked, a hint about that provider only, and errors that name the real cause.
Happened:
- The form opens on "Groq (free, recommended)" with Groq's guide, so a quick paste sends the OpenCode key to Groq to be checked, and the answer is about Groq.
- Under "API key", every provider shows "Cloudflare calls it an API token."
- A key that's too short, though made only of letters and dashes, gets "Paste the key exactly as the provider shows it: letters, digits, dashes and underscores." It doesn't say it's too short, and the field is emptied (on purpose), so the mistake can't be seen.
Everything after that is excellent: one press, and the page says what's in use. Screenshots: t1/shots/j3-ai-settings.png, t1/shots/j3-opencode-form.png.

## Suspected files and cause
The palette's "Add an AI key" link has no provider; /ai/keys/new/ could take `?provider=opencode_go`. `apps/ai/forms.py` `ConnectForm.api_key` help text is shared by all providers; `key_format` has one message for wrong characters and wrong length.

## History
- cycle 1: logged
- fixer-ai, 76ce6e2: the palette has a line for each provider, so "opencode" opens the form with OpenCode Go picked (the Replace page when there's a key); the Cloudflare hint shows only for Cloudflare; a short key is said to be too short.
- cycle 1 retest: 'opencode' in the palette opens the form with OpenCode Go picked and its own guide; a short key gets 'That looks too short' and the choice stays; the Cloudflare hint shows only for Cloudflare (tester 1, 689c8fc)
