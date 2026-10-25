---
name: live-ai-check
description: Check an AI change against a real provider (Groq by default) in this Django app - seed or reuse the DEBUG dev user with seed_dev_credentials, turn AI on, run a real chat, proposal or suggestions turn through the gateway (rate-limit waits included), then read LLMCallLog for status, tokens, blocks and errors. Use in step 4 of /build when a task changes a prompt builder, tool, schema, routing, the gateway or pacing; not for AI-free changes or offline tests (fake providers cover those).
---

What to check: $ARGUMENTS (if empty, the AI path the current task added or changed)

Needs the dev-only key in the environment (`GROQ_API_KEY`; Cloudflare and Anthropic optional).
If it's missing, say so and skip the live part. Never ask for a key in chat or print one.

1. **Dev user.** `DJANGO_DEBUG=True .venv/bin/python manage.py migrate -v0`, then reuse
   `dev@example.com` if it exists; else create it in `manage.py shell -c` with a verified primary
   allauth `EmailAddress` (as in the `browser-check` skill).
2. **Keys and AI on.** `DJANGO_DEBUG=True .venv/bin/python manage.py seed_dev_credentials --email dev@example.com`
   (it checks each key with the provider first), then `apps.ai.services.set_enabled(Actor.for_user(u), True)`
   in `manage.py shell -c`. Give the user just enough data for the turn (default categories come
   with the user; add income, expenses or transactions through the app's services).
3. **Run a real turn**, from a script in the scratchpad run with `manage.py shell < script.py`:
   - chat and proposals: `apps.ai.chat.dry_run(user, text, today, on_wait=print)` (saves nothing,
     sleeps through waits); print `answer`, `drafts`, `tools_used`, `errors`, `rounds`, tokens
     and `waited`. For the saved path (PendingTurn, proposals), use the page in `browser-check`.
   - suggestions: `apps.ai.suggestions.run(user, TimeBudget(60))` (`apps.core.timebudget`), print the result.
   - many messages or a model comparison: `manage.py ai_eval --provider groq --model <id> --email dev@example.com [--case <id>]`.
4. **Read the call log**: `LLMCallLog.objects.filter(user=u).order_by("-created_at")[:10]`, printing
   task, model, status, blocked_kinds, error, tokens_in/out and latency_ms (never `payload` or
   `response` in full: they're redacted, but keep output short).
5. **Clean up** test data you added (keep `dev@example.com` and its keys for later runs) and
   report: what was asked, what came back, tokens per call, waits, and anything wrong.

Checks that prove it worked:
- Every call is `ok` (or `blocked` only where the task expects the scanner to block).
- The answer or proposals match the task's intent, and numbers come from Python (`unverified` is empty).
- Tokens per call are in line with the earlier live runs in docs/progress.md; say if they grew.

Gotchas:
- Rate-limit memory is in the default per-process cache, so a shell run doesn't know the dev
  server's recent calls. Its first call can hit a 429 and back off: that's expected, not a bug.
- On Groq's free tier, back-to-back runs wait for the minute's tokens to refill. Space them out
  rather than lowering max_tokens to make a check pass.
- Models sometimes ask a question instead of proposing. Run the turn 2-3 times before calling it a
  bug, and add a case to `apps/ai/evals/cases.json` if it's a real pattern.
- Everything here is DEBUG only: the commands refuse to run without `DJANGO_DEBUG=True`.
