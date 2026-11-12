# Feature: One-off expenses in forecasts

## Goal
Every forecast in the app averages recent spending: the runway, term savings, scenarios, the
month-end projection, the "usual" week and month in check-ins and summaries, "tighten my budget
this week" and the AI's financial profile. One trip (flights, hotel, meals away) lifts those
averages for months, so next month's prediction is wrong in the gloomy direction. This feature
recognises big one-off expenses, leaves them out of forecasts by default, and always says how much
was left out, with a switch to put it back in. Actual totals (charts, budgets, the month's
spending) never change.

## User flow
1. **Automatic.** A single expense is a one-off when it is at least $250 (CAD equivalent) and at
   least 3x the median purchase in its top-level category over the last 12 months, and it isn't a
   recurring charge. No setup needed; it applies to past rows as soon as the feature ships.
2. **Trips.** Planning → Trips: add a trip with a name and start and end dates. Every expense in
   those dates counts as one-off (meals and taxis included), except recurring bills that happened
   to fall inside (rent, phone), which stay in.
3. **Your call always wins.** On a transaction's edit page, "One-off" is Automatic (default),
   Always one-off or Never one-off. The transaction list shows a "One-off" badge (with "trip" or
   "large purchase" as the reason).
4. **One-off spending page** (under Transactions): every one-off in the last 12 months with its
   reason ("3.4x your usual Travel purchase", "In trip: Montreal", "Marked by you"), totals per
   month, and Mark / Unmark buttons.
5. **Every forecast says what it left out.** Runway, Terms, Scenarios, the month-end projection
   (Trends and the dashboard), check-ins and monthly summaries show a line such as "Leaving out
   $2,340 of one-off spending (Montreal trip, 1 large purchase) from this average. Include it."
   "Include it" reloads that page with one-offs counted (`?one_offs=include`) and the line then
   reads "Including $2,340 of one-off spending. Leave it out." Nothing is saved: every visit starts
   with one-offs left out. When nothing is left out the line doesn't appear.
6. **The AI** gets averages without one-offs and the amount left out, so it can say "your usual
   month is $1,900, not counting $2,340 for your trip". Its tools that return averages take an
   optional `include_one_offs`.

## Data changes
- `Transaction.one_off`: choice `auto` (default) | `yes` | `no`, set only by the user. A plain
  field with a default, so the migration needs no backfill. Whether an `auto` row *is* a one-off is
  computed when read, not stored: the rule depends on the rest of the history (the category's
  median moves as months pass), and storing it would go stale.
- New `planning.Trip` (OwnedModel): name (enc), start_date, end_date (end ≥ start, at most 90
  days), audited services, scoped CRUD pages. Migration.
- No new setting: the per-page switch is a query parameter.

## How it works
- New `apps/transactions/oneoffs.py`: `OneOffs.for_user(user, first, last)` loads the user's
  expense rows, trips and overrides once and answers `is_one_off(row)`, the reason, and totals
  (amount, count, trips) for any span. The category medians use the 12 months before each row's
  date, so a row's status doesn't depend on which page asks. Uncategorized rows compare against
  all expenses. A category with fewer than 5 purchases in the window uses the all-expenses median.
  Recurring = merchant key in `recurring.expense_keys` or a detected recurring charge.
- The two shared row helpers take an optional exclusion: `insights.charts.income_vs_expenses` /
  `_rows` and `insights.trends.expense_rows`. Forecast callers pass it; chart and actual-total
  callers don't, so they stay exactly as they are. The three inline queries
  (`scenarios.category_stats`, `tighten.week`) get the same filter. Money stays Decimal, all in
  Python.
- One template partial for the notice and its switch, used by every forecast page.

## Touches
- `apps/transactions/` (models, forms, services, views, templates, new `oneoffs.py`, migration)
- `apps/planning/` (Trip model, services, forms, views, urls, templates; `runway.py`,
  `terms.py`, `scenarios.py`)
- `apps/insights/` (`charts.py`, `trends.py` projection and pace, `checkins.py`, `summaries.py`,
  views and templates for the notice)
- `apps/budgets/tighten.py`
- `apps/ai/` (`prompt_data.py` profile and tools, `chat.py` tool schemas and the profile
  fingerprint: add Trip to `PROFILE_SOURCES`), `tests/leak/` (the trip name never reaches the AI)
- `tests/test_cross_user_access.py` (Trip and one-off routes), docs

## Risks and conflicts
- **Logged decisions this refines, not reverses.** Runway (2026-10-25) averages "the trailing 3
  months"; scenarios (2026-10-28) use the "3-month average"; the projection's pace, the check-in's
  12-week average and the summary's 3-month average (2026-10-28) all become "... not counting
  one-offs". The windows, coverage rules and formulas stay. The new decision says so explicitly.
- **Thresholds are code constants** ($250, 3x, 12 months, 5 purchases), in line with the
  "Proactive insights" decision (card thresholds are constants, no settings). Overrides cover the
  cases the rule gets wrong.
- **False positives.** A big but genuinely regular purchase (a yearly insurance premium paid as
  one charge, a laptop every few years). Recurring detection covers yearly charges once it has seen
  two; until then the user can mark it "Never". The notice makes any exclusion visible.
- **Stored check-ins and summaries** keep the numbers they were written with; only new ones use
  the new averages. Worth a line on those pages? No: their numbers are already labelled by date.
- **Budgets are untouched**: a trip still counts against this month's Dining budget. That's the
  chosen scope; "leave one-offs out of budgets" is a separate idea (below).
- **AI cache.** `FinancialProfile` is fingerprinted on its sources; overrides change
  `Transaction.updated_at`, but trips are a new source and must be added, or the profile goes stale.
- **Privacy.** Trip names are encrypted and never sent to the AI (the AI sees "1 trip", amounts
  and dates). Leak tests get a planted trip name.
- **Performance.** One extra 12-month expense query per forecast page, already the size the
  charts load. Medians computed in Python per category.

## Out of scope
- Leaving one-offs out of budgets, safe to spend, rollover or actual charts.
- Remembering the include switch between visits, or a global setting.
- The AI marking or proposing one-offs (could become a propose tool later).
- Spreading a one-off over months (amortising a big purchase) or planning future trips as
  expected expenses; the scenario simulator's one-off lever already covers "what if I take a trip".
- Changing the insight cards' month-over-month comparisons (they compare actuals).
