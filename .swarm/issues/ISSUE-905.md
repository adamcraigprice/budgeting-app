# ISSUE-905: No warning when a small limit can't fit another question
Status: VERIFIED
Severity: S3
Owner: fixer-ai
Area: AI health
Tester: release review for v1.6 (read in the code at b77e1c5)

## What happens and where
`health.py:90` looks at 80% only. With a 20,000 limit and 15,500 used, the answer's reserve never fits, and nothing says so.

## Expected
Also compare what's left with what a question needs.

## History
- release review: logged
- fixer-ai, real: at 15,500 of 20,000 (OpenCode Go) the question was refused and nothing said so before. What's left is now compared with a usual question plus the room the gateway keeps for the answer on the provider in use: "This month's AI limit has 4,500 tokens left, and a question needs about 18,000. It starts over on …" with Raise the limit, wherever a question can be asked. The Activity page's "room for about N questions" counts the same way.
- retest at febbe0d (orchestrator): read in the code and covered by its tests. VERIFIED.
