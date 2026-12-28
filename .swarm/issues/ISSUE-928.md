# ISSUE-928: Two AI eval cases expect the wrong date for "yesterday"
Status: OPEN
Severity: S3
Owner: fixer-ai
Area: AI eval (`apps/ai/evals/cases.json`), not the app
Tester: orchestrator, live check on Dec 28 (5619914)

## Steps
1. `ai_eval --provider opencode_go --model glm-5.4 --email demo@example.com --case cash-with-no-cash-account`

## Expected, and what happened
The eval's today is 2026-10-25, so "yesterday" is 2026-10-24, and that's what the model answered. `cash-lunch` and `cash-with-no-cash-account` both expect 2026-10-23, so a right answer fails.

## Done when
Both expect 2026-10-24, and an offline test catches a "yesterday" case whose date isn't the day before the eval's today.

## History
- live check: logged. `own-transfers` passed.
