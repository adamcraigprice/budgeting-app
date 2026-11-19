---
name: add-proposal-kind
description: Add a propose tool (an add_/set_/update_/end_/delete_ proposal kind) to this app's AI chat - a Kind in apps/ai/kinds/ that parses arguments (money as text, refs from ai/refs.py), builds and validates the object, gives a Python summary and preview, applies through the app's audited service, declares the models it writes, has a Tweak form and joins a toolset; plus guard, leak and eval coverage and a live check. Use in /build when the chat should propose a new kind of change; not for read-only tools (add-chat-tool) or the proposal lifecycle in apps/ai/proposals.py.
---

Kind to add: $ARGUMENTS

Examples to copy from: `apps/ai/kinds/goals.py` (`AddGoal`; `UpdateGoal` for a ref'd row, its
`model_summary` and `check_draft`), `apps/ai/kinds/planning.py` (`DatedKind.check_draft`),
`apps/ai/kinds/base.py` (`Kind`, `MONEY`, `DATE`, `ref_property`, `parse_money`, `optional`,
`OBJECT_FIELDS`); tests in `apps/ai/tests/test_goal_proposals.py`.

1. **Service first.** The kind writes only through the owning app's audited service (like
   `budget_services.update_fund`) and its model's `full_clean`. If no service exists, add it there
   with its own tests. Never write what `kinds.NEVER_AVAILABLE` lists; nothing moves money.
2. **Kind** in the area's module under `apps/ai/kinds/` (new area: a new module). Name starts with
   its verb (`kinds.base.VERBS`); `label`, a short `description` (says it's only a proposal, use
   only what the user said, ask when something's missing); strict `properties` and `required`;
   `fields` (each stored value's kind; a row is an `OBJECT_FIELDS` key, add one if needed) and
   `writes` (the models `apply` may write). Then `parse` (money via `parse_money`, dates via
   `parse_date`, a row via `refs.find(user, type, arguments["ref"])` with a ProposalError naming
   the read tool to call), `build` (unsaved, or the row edited with `.current` kept for the
   preview), `summary`, `preview` (`{"rows", "months", "notes"}`, all numbers from Python),
   `model_summary` when the summary holds a name the AI mustn't see, `apply` (returns
   `[("create"|"update"|"delete", obj)]`), `form` (the app's own form, or one in `ai/forms.py`
   limited to the fields the kind changes), and `check_values`/`check_draft` for chat-turn
   checks (dates already over, the same row twice in one bundle).
3. **Register** it in `KINDS` in `apps/ai/kinds/__init__.py`. A row it names needs a ref type in
   `apps/ai/refs.py` and a read tool that hands the ref out (add-chat-tool). Put the kind in
   exactly one `Toolset` in `apps/ai/toolsets.py`, next to the read tool that hands out its ref,
   and widen that toolset's `words` for the asks it answers (`test_toolsets.py` checks grouping,
   the `PROMPT_BUDGET` fit and that each eval case picks the toolsets its tools need).
4. **Tests** next to the area's (`apps/ai/tests/test_<area>_proposals.py`): schema accepts a
   valid call, draft values and exact preview rows, every ProposalError (missing value, bad ref,
   another user's ref, archived row), confirm writes through the service as `Actor.ai` with
   `AuditEvent.proposal` set, tweak keeps it pending, and a chat turn through `fake_llm`. Update
   the `set(proposals.KINDS)` list in `test_proposals.py`.
5. **Leak and eval:** add calls to `every_tool_call` in `tests/leak/test_leaks.py` (a good call and
   one that errors), and eval cases in `apps/ai/evals/cases.json` (update the pinned count in `apps/ai/tests/test_eval.py`).

Checks: `.venv/bin/python -m pytest apps/ai tests/leak`, the full suite, ruff and preflight; the
guard tests in `test_proposals.py` (verb, money words, never list) must pass unchanged. Then the
`live-ai-check` skill with two or three plain asks: the model calls the kind (not just a read
tool), the draft is right, `unverified` is empty; note tokens per call.

Gotchas:
- A kind's schema goes out with its toolset: keep descriptions short, or the toolset outgrows
  `PROMPT_BUDGET` (decisions.md, "Toolsets picked in Python to fit the free tier").
- Money is text, never a JSON number; a ref is `"ref"`, never a pk or a name.
- `confirm` rolls back if `apply` writes a model missing from `writes`.
- Deletes are confirmed one by one, never in Confirm all (decisions.md, "AI-first data entry").
- The AI sees plan items' labels only; other typed names (goals, funds, trips, terms) stay out
  of tool results and `model_summary`.
