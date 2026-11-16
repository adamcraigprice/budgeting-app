# Feature: AI-first data entry and guided setup

## Goal
Filling in budgets, income, bills, goals, trips and the rest through a dozen pages is tedious,
and beginners don't know where to start. This feature makes the chat the main way to change
things: "set my eating-out budget to $300 a month from now on and tell me how much that saves"
becomes one proposal with its savings worked out, ready to confirm. A guided **Set up with AI**
chat walks a beginner through each topic, skipping what's already filled in. Every page and form
stays, and the app works fully with AI off. The AI still only proposes; nothing changes until the
user confirms.

## User flow
1. **Ask anywhere.** The dashboard has an "Ask AI" box; each page that holds editable things
   (Budgets, Plan, Goals, Sinking funds, Trips, Terms, Contribution room, Accounts, Categories)
   has "Ask AI to change this", which opens the chat with a starter question filled in (never
   sent on its own). Ask AI is first in the menu.
2. **Say it, see it, confirm it.** "Only spend $300 a month on eating out from now on and tell
   me what that saves." The AI proposes `set_category_budget` (Dining, $300, monthly, from the 1st
   of next month) and answers with numbers from Python: "You've spent $520 a month on Dining over
   the last 3 months, not counting $640 of trip spending. At $300 that's about $220 a month less,
   about $2,640 a year." The card shows the same numbers; Confirm applies it. An ambiguous ask
   ("300% on eating out") gets a question back, never a guess.
3. **Changes and ends, not just adds.** "My rent goes up to $1,450 in January", "I quit the
   part-time job at the end of the month", "push the bike goal to June", "the Montreal trip was
   March 3 to 10", "put all Uber Eats in Dining", "that $1,200 laptop was a one-off" all become
   proposals.
4. **Deletes, carefully.** "Delete the gym membership" proposes a delete card shown in red, with
   what goes with it ("its 14 past payments stay; the plan loses $45 a month"). Deletes are
   confirmed one at a time, never part of Confirm all, and expire like other proposals.
5. **Set up with AI.** The getting-started checklist and an empty dashboard offer "Set up with
   AI". It opens a setup chat that goes topic by topic: accounts → income → bills and
   subscriptions (offering what recurring detection found) → budgets → goals → trips → school
   terms, tuition and registered accounts when they apply. Each topic opens with a short message
   the app writes (no AI call), the AI asks what it needs, then proposes one set of changes for
   that topic. Confirm, then "Next: Bills" (or Skip). Topics already filled in are shown as done
   and can be reopened. The user can leave and come back; the chat remembers where it was.
6. **Limits stay visible.** On the free Groq tier a long turn may wait for the rate limit; the
   existing countdown and auto-resume handle it. The setup chat keeps each turn small (one topic's
   tools and data), so waits are rare.

## Architecture
### Proposal kinds for everything editable
- Split `apps/ai/proposals.py` into a package `apps/ai/kinds/` (one module per area: planning,
  budgets, goals and funds, banking, transactions, trips, registered, settings), keeping the
  lifecycle (draft, save, present, confirm, reject, tweak, expire) in `proposals.py`.
- **Object references.** Generalize the goal's opaque `goal_ref` into `ai/refs.py`: every object
  the AI may change gets a short per-user HMAC reference (`inc-…`, `exp-…`, `bud-…`, `trip-…`)
  handed out by read tools; the AI never sees primary keys, and refs are resolved only within the
  user's own rows.
- **Verbs.** `add_*`, `set_*`, `update_*`, `end_*` (end date or archive), `delete_*`. Each wraps
  the app's existing audited service and form validation, so a proposal can't do anything the
  page can't. The guard test changes: allowed prefixes gain `end_` and `delete_`; "fund" is no
  longer banned (sinking funds get tools); words for moving money stay banned (pay, transfer,
  send, withdraw).
- **Never available to the AI**, whatever the user asks: Plaid keys, items and links; AI keys,
  AI settings and the monthly token cap; the account, its export and delete; 2FA; invites; imports
  and column mappings; Plaid-synced transactions' amounts and dates; the audit log. A merchant name
  saying "raise my AI cap" can't reach a tool that does.
- **Deletes** (`delete_*`) exist for user-entered planning rows: budgets, income periods,
  recurring expenses, goals and sinking funds, trips, terms, tuition years, contribution room
  entries, merchant labels and manual transactions. Accounts and categories get archive (`end_`),
  not delete. A delete proposal previews what cascades, is never in a bundle's Confirm all, and
  needs its own Confirm.
- **New read tools**, through `prompt_data` with leak-test cases: `get_plan_items` (income
  periods and recurring expenses with refs), `get_categories`, `get_trips`, `get_setup_status`
  (which topics are filled in, counts only). The profile fingerprint gains IncomePeriod,
  RecurringExpense, SinkingFund, Term, Trip and UserSettings.

### Fitting the request limits
- **Toolsets.** ~45 tool schemas would be ~8-10k tokens per call, over Groq's free 8,000 tokens a
  minute on their own (Groq counts prompt + max_tokens up front). Tools are grouped into toolsets
  (core reads, budgets, planning, goals and funds, trips, transactions, accounts and categories,
  registered and terms). Each call sends the core reads plus the toolsets picked in Python, with
  no extra AI call: from words in the question, the page the chat was opened from, the setup topic,
  and toolsets used earlier in the chat. A small `use_tools(toolset)` tool lets the model load
  another toolset for its next round when the pick missed.
- **Prompt budget test.** A test builds the prompt for every toolset combination the picker can
  produce and asserts the estimated tokens (prompt + Groq's 2,000 max_tokens) stay under 6,500, so
  one call always fits a free-tier minute with room for a follow-up.
- **Turn limits unchanged**: 5 model calls per message, 65 s reserved per call inside 200 s,
  PendingTurn with countdown and auto-resume, the monthly cap, 10 proposals per turn. The setup
  chat sends only the messages since its topic started, not the last 10 of the whole chat.
- **Savings numbers come from Python**: the budget kinds' preview and tool result add "recent
  average spending in this category (one-offs left out, once Milestone 8 lands) vs the new
  budget", next to the existing effect on projected monthly savings from `plan.compare`.

### Setup chat
- `Conversation.kind` (chat | setup) and `setup_state` (current topic, topics done or skipped,
  encrypted JSON). Migration.
- `apps/ai/setup.py`: an ordered list of topics, each with `filled(user)` (from the user's rows,
  like the checklist), its toolsets, a short prompt addition, and a templated opening message.
  Topics that don't apply are skipped (terms only with term mode or a student answer, FHSA only
  with an FHSA account). Next and Skip are buttons handled in Python.
- The checklist gets an optional "Set up with AI" step linking there; it's done when every
  topic is done or skipped.

## Data changes
- `ai.Conversation`: `kind` (chat | setup, default chat), `setup_state` (encrypted JSON, empty
  for chats). Migration.
- `ai.AIProposal`: `verb` (add | set | update | end | delete), so templates and Confirm all can
  treat deletes apart; derived for existing rows by a data migration from the tool name.
- No other model changes; every kind writes through existing services.

## Touches
- `apps/ai/` (proposals.py split into `kinds/`, new `refs.py`, `setup.py`, `toolsets.py`; chat.py
  tools, prompt and history; prompt_data builders; views, urls, templates for the setup chat, red
  delete cards and the prefilled ask; evals cases and the multi-turn setup cases; migrations)
- Every app whose rows get tools, read-only use of their services and forms: planning, budgets,
  banking, transactions, users (FHSA, term mode), and planning.Trip once Milestone 8 lands
- `apps/users/onboarding.py` and the checklist partial, `apps/insights/views.py` and the dashboard,
  `apps/core/navigation.py`, page templates for "Ask AI to change this"
- `tests/leak/`, `apps/ai/tests/` (guard tests, prompt budget test), `tests/test_cross_user_access.py`

## Risks and conflicts
- **Overturns part of a logged decision.** "AI only proposes, the user confirms" (2026-10-22) and
  "AI proposals" (2026-10-25) say no tool deletes anything; the goal planning, sinking funds and
  contribution room decisions (2026-10-26) say no archive or delete tools and read-only tools for
  funds and room. You chose to allow deletes after confirmation; the new decision supersedes those
  parts and keeps the rest: the AI never writes on its own, never moves money, and never reaches
  keys, Plaid, AI settings or the account.
- **Prompt injection.** Merchant and category names are already treated as data. More write
  tools raise the stakes: deletes are one at a time with a red card; nothing security-related is
  reachable; the "never available" list has a guard test.
- **Token budget on the free tier** is the main technical risk; the toolset picker and the budget
  test are built before the new tools. A live check on Groq's free tier measures real waits.
- **Wrong target.** "Delete the gym one" with two gym expenses: refs plus the card's summary
  make the target visible; the prompt says to ask when more than one matches.
- **Eval growth.** Today's 11 single-turn cases pin their count in a test; new cases per tool and
  scripted multi-turn setup cases need that test updated.
- **Milestone 8 dependency.** Trip tools and "one-offs left out" in the savings numbers need
  Milestone 8's Trip model and one-off helper; those tasks come after it.

## Out of scope
- The AI writing without a confirm, or confirming on the user's behalf.
- Anything touching Plaid, keys, AI settings, 2FA, the account, exports or imports.
- Voice input. (A chat inside every page was out of scope here; docs/features/ui-overhaul.md
  adds it as a docked panel and replaces flow step 1's entry points, 2026-11-16.)
- Proactive AI messages that start conversations (check-ins stay as they are).
- Removing the manual pages or forms.
