# Feature: Investment holdings without Plaid

## Goal
Some investment accounts show a balance but no holdings because Plaid doesn't offer Investments
for the bank. The CIBC TFSA is the example: `/accounts/get` returns it as `investment` / `tfsa`,
but `/investments/holdings/get` answers `PRODUCTS_NOT_SUPPORTED`, and CIBC's institution product
list in Plaid has no `investments`. The sync swallows that error (`NOTHING_YET`), so the account
page shows an empty state that reads like a bug. This feature says why holdings are missing, lets
the user enter holdings by hand, checks that TFSA contribution room still counts the account, and
later imports holdings from a CIBC file.

## User flow
1. Open an investment account whose Plaid item can't provide holdings. The page says "CIBC doesn't
   share holdings through Plaid. Only the balance is available." with links to add holdings by hand
   (and, later, to import).
2. "Add holdings" opens a form: an "as of" date and rows of security name, ticker, quantity, price,
   value and currency. Saving replaces that day's snapshot. The account page shows the holdings with
   their date and the difference between the account balance and the holdings total, labelled cash
   or unallocated.
3. Net worth allocation uses the newest holdings as it does today, so a manual snapshot appears as
   a real allocation instead of one "Balance only" slice.
4. The contribution room page counts the CIBC TFSA's deposits from its regular transactions (they
   are already counted when a registered account has no Plaid investment activity); a note on the
   account page says so.
5. Later: upload a CIBC holdings or activity file into the import review, and confirm it to create
   the snapshot.

## Data changes
- `PlaidItem` or `Account`: a `holdings_status` (ok, unsupported, unknown), set by
  `plaid_sync.investments`. Migration (use the write-migration skill).
- `Security`: manual securities have no Plaid ID. Either make `plaid_security_id` blank for manual
  rows with a unique constraint on (user, ticker, name) for them, or use a synthetic
  `manual:<ticker>` key. Free-text name and ticker, run through the same identifier stripping; never
  an ISIN, CUSIP or SEDOL. A matching existing Security is reused.
- `HoldingSnapshot`: no change expected. A holdings source marker (plaid or manual) is needed on
  the account or the snapshot so manual entry turns off if Plaid starts returning holdings.
- Task 4 needs no data change. The CIBC import (task 5) may add an import kind for holdings.

## Touches
- `apps/plaid_sync/investments.py`, `apps/plaid_sync/sync.py` (record unsupported)
- `apps/banking/models.py`, `services.py`, `views.py`, `urls.py`, `forms.py`,
  `templates/banking/account_detail.html` (empty state, add-holdings page)
- `apps/banking/networth.py` and `apps/insights` allocation (manual snapshots, balance vs holdings)
- `apps/planning/contributions.py` (test only, rule fix if CIBC deposits aren't flagged)
- `apps/imports/parsers/` and the import review (task 5)
- Tests for each; cross-user URL test covers the new pages; docs (architecture, decisions,
  progress, roadmap)

## Risks and conflicts
- Decision "Balances and investments" (2026-10-24) says holdings come from Plaid and Sync never
  adds accounts. Manual holdings extend it, so log a decision.
- Decision on CSV imports (2026-10-23) says Wealthsimple buys and sells are skipped until holdings
  arrive. Deriving holdings from activity (task 5) revisits it: flag it before building.
- A manual snapshot goes stale while the balance moves. Always show the "as of" date and the
  difference from the balance; never revalue holdings from the balance.
- If Plaid later returns holdings for the item, Plaid's snapshot wins for that account.
- The AI chat's `get_holdings` sends types only; manual securities must follow the same rule, and
  leak tests must cover the new prompt data.
- Rules: money is Decimal, all queries scoped to request.user, writes go through audited services.

## Out of scope
- Live prices or revaluing holdings from market data.
- Investment returns tracking (Milestone 7 item).
- Manual investment transactions (buys, sells) beyond what a CIBC import needs.
- Any change to what the AI is sent.
