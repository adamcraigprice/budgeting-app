# ISSUE-907: AI settings says the AI can't answer when another key still can
Status: VERIFIED
Severity: S3
Owner: fixer-ai
Area: AI settings
Tester: release review for v1.6 (read in the code at b77e1c5)

## What happens and where
`connections.py:149`: a refused Groq key and a working Cloudflare key; `routing.py:234` still sends the chat to Cloudflare.

## Expected
Judge the provider the chat would really use.

## History
- release review: logged
- fixer-ai, real: with a refused Groq key and a working Cloudflare one the page said AI features can't answer. It now judges the provider the chat goes to: "Answers come from GPT-OSS 120B with your Cloudflare Workers AI key." The refused key's line says what still waits for it: "Groq no longer accepts this key, so category suggestions, tidier merchant names and check-ins and monthly summaries wait. Replace it."
- retest at febbe0d (orchestrator): read in the code and covered by its tests. VERIFIED.
