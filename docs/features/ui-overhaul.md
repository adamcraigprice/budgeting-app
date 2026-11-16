# Feature: UI overhaul (five sections and an assistant on every page)

## Goal
The sidebar lists 21 pages in three groups plus 4 more in the account menu, the dashboard stacks
ten cards, and the AI chat is one page among many. This feature regroups everything into five
sections ordered by how often they're used, gives each section a short tab row, moves set-up-once
pages into Settings, restyles the app to a calm, minimal look, and docks the assistant on every
page so a change can be asked for, previewed and confirmed without leaving the page it's about.
No page is removed, no URL changes, and the app still works fully with AI off and without JS.

## User flow
### 1. Five sections
The sidebar holds five items with icons, then the account menu:

| Section | Used | Tabs (in order) | Under "More" |
|---|---|---|---|
| **Home** | daily | none (one page) | |
| **Assistant** | daily | Chat, Proposals, Suggestions, Activity | |
| **Spending** | daily to weekly | Transactions, Budgets, Insights, Trends | |
| **Plan** | monthly | Monthly plan, Goals & funds, Bills, Runway | Scenarios, Trips, Terms (term mode), Contribution room |
| **Accounts** | weekly, set-up | Accounts, Net worth, Import, Bank connections | |

Why these groups: Spending is "what happened" (transactions feed budgets, budgets feed insights
and trends, and people move between them in one sitting). Plan is "what's ahead" (income and
bills make the plan, the plan drives runway, goals and funds draw on what the plan leaves).
Accounts is "what I have and how it gets in" (balances, net worth, and the two ways data
arrives). Assistant gathers everything the AI produces that waits on the user.

- A section's tabs are a row under the page title. At most four show; the rest sit in a "More"
  menu (a `<details>`, so it works without JS). The tab whose pages hold the current URL is
  marked, as the sidebar item is today.
- Renames: "Recurring & subscriptions" becomes **Bills**; "Goals" and "Sinking funds" share one
  tab, **Goals & funds**, with a two-button switch between the two pages; "Ask AI" becomes
  **Assistant**; "Dashboard" becomes **Home**.
- Pages reached from inside a tab stay where they are: plan items and net pay under Monthly
  plan, one-offs under Transactions, the Plaid guide under Bank connections.
- **Settings** (account menu) becomes the one place for set-up-once things, as a page of grouped
  links: *Preferences* (theme, term mode, FHSA details), *Organize* (Categories, Labels, Import
  column mappings), *Assistant* (AI on/off, keys and models, monthly limit), *Security*
  (two-factor, password), *Your data* (privacy note, export or delete, change log), *Getting
  started* (checklist, Plaid guide). The account menu shrinks to Settings and Sign out.
- **Phones** (under 900px): the sidebar is replaced by a bottom bar with the same five items;
  the section tabs scroll sideways. The Menu button goes away.

```
+-----------+--------------------------------------------+
| Budget    |  Spending                          [Ask]   |
|           |  Transactions  Budgets  Insights  Trends   |
| Home      |  -------------=======-------------------   |
| Assistant |                                            |
| Spending  |  (page)                                    |
| Plan      |                                            |
| Accounts  |                                            |
|           |                                            |
| you@...  v|                                            |
+-----------+--------------------------------------------+
```

### 2. Assistant on every page
- With AI on, every signed-in page has an **Ask** button in the page header. It opens the
  assistant as a panel on the right; the page stays visible and usable beside it (at 1200px and
  wider the page narrows; from 900 to 1200px the panel overlays; on phones it's a full-screen
  sheet opened from the bottom bar's Assistant item).
- The panel is the existing chat: the same questions, tools, wait countdown and proposal cards.
  It continues the conversation the panel last used (kept for the session) and has "New chat"
  and "Open full page" links. It knows which page it was opened on, which picks the toolset for
  that page as `?from=` does today; only the page's key is used, never the page's content.
- Each section offers two or three starter questions in the empty panel ("Set a budget for…",
  "What changed in my spending this month?"). A starter fills the box and is sent only when the
  user presses Ask.
- A proposal card in the panel has Confirm and Reject. Confirm applies it through the same
  service as today, then the page behind reloads with the panel still open, so the new budget
  or plan row is visible at once. Tweak and delete cards open the full page, as today.
- The Assistant item in the sidebar shows a count when proposals or suggestions are waiting.
- With AI off there is no Ask button; the Assistant page explains how to turn it on, and every
  page works as before. Without JS the Ask button is a plain link to the Assistant page with
  `?from=<page>`.
- The full Assistant page stays for long conversations, chat history, the proposals and
  suggestions lists, AI activity and (Milestone 9) the setup chat.

```
+-----------+-----------------------------+------------------+
| Home      | Spending            [Ask]   | Assistant      x |
| Assistant | Transactions Budgets ...    | New · Full page  |
| Spending  |                             |                  |
| Plan      | Dining     ####----  $310   | You: set dining  |
| Accounts  | Groceries  ##------  $120   |  to $300         |
|           |                             | [Dining $300/mo] |
|           |                             |  saves $220/mo   |
|           |                             | [Confirm][Reject]|
|           |                             | [ Ask...       ] |
+-----------+-----------------------------+------------------+
```

### 3. Home
Home answers "how am I doing and what needs me" on one screen:
1. **Key numbers** in one row: safe to spend today, spent this month against budgets, month-end
   projection, net worth. Each links to its page.
2. **Needs you**: one list of everything waiting (bank connections to reconnect, imports to
   review, proposals and AI suggestions, an unread check-in, contribution room warnings,
   detected subscriptions), each a line with one action. Empty when nothing waits.
3. **Insights**: the top three cards, with "See all".
4. **This month**: the spending-by-category chart with the month pager.
The getting-started checklist shows above all of this until done or hidden. "Spending over
time" and "Income vs expenses" move to Trends.

### 4. Look
Calm and minimal: a neutral background, one accent colour, more space between things, large key
numbers, fewer borders (cards separate by space and a faint surface, not outlines), one page
header pattern (section name, tabs, page title, one primary action), simple line icons in the
navigation. Light and dark themes, system fonts and the hand-written stylesheet stay.

## Data changes
None. No models or migrations. The panel's current conversation id is kept in the session;
whether the panel is open is kept in the browser's `localStorage` (a convenience, the page works
without it).

## Touches
- `apps/core/navigation.py` (sections, tabs, "More", badges; replaces the three groups),
  `apps/core/context_processors.py`, `templates/base.html`, `static/js/layout.js`
- `static/css/app.css` (tokens, layout, components), a line-icon sprite under `static/`
  through `scripts/vendor_assets.sh`, `tests/test_design.py`
- `templates/users/settings.html`, `apps/users/views.py` (Settings as the hub)
- `templates/insights/dashboard.html`, `templates/insights/trends.html`,
  `apps/insights/views.py` (Home's key numbers and "Needs you"; two charts move to Trends)
- `apps/ai/views.py`, `apps/ai/urls.py` (the panel endpoint, confirm and reject from the panel),
  `templates/ai/` (panel partial, chat page tabs, proposal cards), `static/js/chat.js` and a new
  `static/js/dock.js`, `apps/ai/toolsets.py` (`PAGES` covering every section, starter questions)
- Page headers across `templates/` (section tabs come from base.html; pages lose their own
  cross-links that the tabs replace), `templates/budgets/` (the Goals/Sinking funds switch)
- Tests: navigation, design, `tests/test_cross_user_access.py` (the panel endpoint), chat and
  proposal view tests, browser checks at 390px and desktop in both themes
- `docs/architecture.md` (Layout and styling, AI chat), `.claude/skills/` project skills that
  name the sidebar groups (add-owned-feature, add-chart: with your approval)

## Risks and conflicts
- **Reverses a logged choice.** "Toolsets picked in Python…; a topic-by-topic setup chat"
  (2026-11-12) and the AI-first spec say pages link to the one chat and rule out "a chat inside
  every page". You chose the docked panel on 2026-11-16; the new decision supersedes that part
  only. The AI still only proposes, the user still confirms, and the panel runs the same
  `chat.ask` with the same limits.
- **Replaces part of "Own stylesheet, sidebar navigation and a theme cookie"** (2026-10-24): the
  three sidebar groups become five sections with tabs, and the Menu button becomes a bottom
  bar. The stylesheet, tokens, theme cookie and contrast test stay.
- **Overlaps Milestone 9's "AI-first entry points" task** (dashboard Ask box, "Ask AI to change
  this", Ask AI first in the menu). The panel and its starters do that job, so the task is
  replaced by this milestone's assistant tasks.
- **Two chats on one page.** The Assistant page already holds `#chat-panel`; the Ask button and
  panel are left off every `/ai/chat/` page. Plaid Link pages (their own CSP) and signed-out
  pages have no panel either.
- **CSP.** No inline script or style: the panel loads by htmx from our own origin, open/close is
  an Alpine CSP component, icons are a same-origin SVG sprite referenced with `<use>`.
- **Page context is a key, not content.** The panel sends the page's key from
  `core.navigation`, checked against `toolsets.PAGES`; nothing on the page is read into a
  prompt, so the "never send banking identifiers" rule is untouched.
- **Token budget.** Unchanged: the same picker and 6,500-token test; new `PAGES` entries must
  keep every combination under it.
- **Stale after a confirm.** Reloading the page behind the panel is simple and always right, at
  the cost of a flash; partial refreshes per page are out of scope.
- **Muscle memory and docs.** Every label that moves (Categories, Labels, Recurring) is named in
  help text, the checklist, the Plaid guide and empty states; the build greps for old names.
- **Size.** Seven sessions touching most templates; each task leaves the app working and
  shippable on its own.
- **Stale chat header.** The chat page still says the AI "can never delete anything", wrong
  since delete proposals landed; the Assistant page task fixes the wording.

## Out of scope
- Merging pages (Insights with Trends, Net worth into Accounts) or removing any page or form.
- Changing URLs, models, the chat's tools, limits or prompts.
- A CSS framework, web fonts, animations beyond the panel sliding in, or a redesign of charts.
- The panel refreshing parts of a page in place, reading page content, or starting
  conversations on its own.
- The mobile PWA and native apps (Milestone 7 ideas).
