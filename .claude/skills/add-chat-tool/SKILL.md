---
name: add-chat-tool
description: Add a read-only tool to this app's AI chat - a prompt_data builder (string amounts, no names or identifiers), the tool's strict schema, label and run_tool branch in apps/ai/chat.py, its toolset and words in apps/ai/toolsets.py, a prompt rule if needed, a leak-test builder case and tool call, chat tests, and a live check. Use in /build when a task lets the chat read something new (runway, goals, scenarios, contribution room); not for propose tools that change data (apps/ai/proposals.py) or for AI suggestions.
---

Tool to add: $ARGUMENTS

Examples to copy from: `get_runway` and `get_week_tightening` (commit ddc0a53): their builders
`runway` and `week_tightening` in `apps/ai/prompt_data.py`, their entries in `READ_TOOLS`,
`TOOL_LABELS` and `run_tool` in `apps/ai/chat.py`; for the toolset step, `get_investment_returns`
in the `accounts` toolset (`apps/ai/toolsets.py`); `test_runway_tool*` in
`apps/ai/tests/test_chat.py`, and their cases in `tests/leak/test_leaks.py`.

1. **Numbers in Python first.** The figures come from a plain module in the owning app (like
   `apps/planning/runway.py`, `apps/budgets/tighten.py`), in Decimal and with its own tests.
   The chat never computes them.
2. **Builder** in `apps/ai/prompt_data.py`, named after the tool and added to `__all__`. It takes
   `user` (and `day` and arguments) and returns a plain dict. Amounts are strings through
   `_money()`, with keys ending `_cad`. Dates are ISO. It sends totals and category names only:
   never account or institution names, last 4 digits, merchants' raw text, notes or IDs. Put
   the answer the user usually wants first, under a clear key, and add a short `note` for what
   the numbers do and don't include. If there isn't enough data, return an `error` string
   rather than raising.
3. **Tool** in `READ_TOOLS` via `_tool(name, description, properties, required)`: a description
   that says what it returns and its arguments' defaults, with bounded arguments (`enum`,
   `minimum`/`maximum`, `maxLength`). Add a `TOOL_LABELS` entry and a `run_tool` branch that
   checks the arguments again (raise `ToolInputError` with a message the model can act on) and
   returns `(builder(...), label)`.
4. **Toolset** in `apps/ai/toolsets.py`: put the tool in exactly one `Toolset`'s `tools` (only
   the four everyday reads are in `CORE`), and widen that toolset's `words` so the plain
   questions it answers pick it (live runs found a missed toolset: "Did my RRSP make or lose
   money?"). A new toolset needs a `key`, a short `about` and its words, and a page key in
   `PAGES` if a page should bring it first. `apps/ai/tests/test_toolsets.py` checks every tool is
   grouped once, every toolset fits `PROMPT_BUDGET` on its own, and each eval question picks the
   toolsets its tools need; add a words test for the new questions.
5. **Prompt rule** in `SYSTEM_PROMPT` in `chat.py` only if live runs show the model misreading the
   result. Keep it to one line, since every call pays for it.
6. **Leak tests:** add a `BUILDER_CASES` entry that plants the data the builder reads (reuse the
   `with_*` helpers, adding one if needed), and the tool's calls to `every_tool_call`.
   `test_every_prompt_builder_has_a_leak_case` fails until you do.
7. **Chat tests:** test the result's exact values and key order, the label, that a name or
   last 4 digits never appear (`json.dumps`), that the schema accepts `{}` or the defaults, a
   `ToolInputError` for a bad argument, and the no-data result.

Checks: `.venv/bin/python -m pytest apps/ai tests/leak`, then the full suite, ruff and
preflight. Then run the `live-ai-check` skill with two or three plain questions the tool should
answer. Check that the model calls the tool, quotes its numbers (`unverified` empty) and leads
with the main figure, and note tokens in per call.

Gotchas:
- A tool's schema goes out with its toolset (decisions.md, "Toolsets picked in Python to fit the
  free tier"). Keep descriptions short: a toolset that outgrows `PROMPT_BUDGET` fails the fit test.
- Live runs showed models quoting a side figure when it came first: order the dict's keys.
- A tool that changes data is a propose tool in `apps/ai/proposals.py`, never a read tool.
