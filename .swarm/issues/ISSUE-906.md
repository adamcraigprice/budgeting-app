# ISSUE-906: Keep both on an old card says both are waiting, then one expires
Status: VERIFIED
Severity: S3
Owner: fixer-ai
Area: Assistant, proposal cards
Tester: release review for v1.6 (read in the code at b77e1c5)

## What happens and where
`proposals.py:296`: a proposal over 7 days old expires on the next load.

## Expected
Start its seven days again, or say it has expired.

## History
- release review: logged
- fixer-ai, real: Keep both on a card proposed 8 days ago said both were waiting and the next page had expired it. Keeping now starts the seven days again for both cards. When the later one is decided or expired already, the message is "This change is waiting for you again." instead of "Both changes are waiting for you."
- retest at febbe0d (orchestrator): read in the code and covered by its tests. VERIFIED.
