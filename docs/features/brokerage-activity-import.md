# Feature: Brokerage activity import and derived holdings

## Goal
Investment accounts that Plaid can't read holdings for (CIBC today, and any brokerage Plaid
doesn't cover) can only show a balance or holdings typed in by hand. This feature takes the
approach of [wealth-sleuth](https://github.com/Heatch/wealth-sleuth): treat a brokerage's
**transaction (activity) export as the source of truth**, normalise it into one investment
ledger, and **derive the holdings** by replaying the ledger (buys add shares and cost, sells
remove them at average cost, transfers move shares, splits change the share count but not the
total cost, a spinoff moves part of the cost to the new security, and cash is the sum of the
cash amounts per currency). It supports the same three brokerages as wealth-sleuth:
**Wealthsimple** (activity CSV), **Qtrade** (the HTML-table `.xls` export) and **Disnat**
(Excel export). Derived holdings then appear on the account page, in net worth allocation and
in TFSA/FHSA/RRSP contribution room, the same way Plaid's do.

## User flow
1. On Import, pick an activity file from Wealthsimple, Qtrade or Disnat and the investment
   account it belongs to. The format is recognised from the file itself (a CSV header row, an
   HTML table or an Excel workbook) and its header row, as the existing CSV layouts are.
2. The review lists the parsed rows: date, type (buy, sell, dividend, interest, deposit,
   withdrawal, transfer, tax, fee, split/corporate action, other), security (ticker and name,
   identifiers stripped), quantity, price, amount, currency. Rows already imported (same
   fingerprint) are marked as duplicates and skipped. Unrecognised types show as "other" and
   can be confirmed anyway.
3. Confirm saves the rows as investment transactions on the account (the ledger Plaid already
   fills), never as budget transactions, so they don't touch budgets or spending charts.
   Contributions and withdrawals of a registered account are flagged for contribution room.
4. After confirm (and after undo), the app rebuilds the account's **derived holdings**: one
   snapshot dated the last activity date, each security valued at its most recent trade price
   from the files, with quantity, book cost (average cost) and a cash row per currency. The
   account page says "Derived from imported activity" with the date, the book cost next to the
   value, and the balance difference as it does for hand-entered holdings.
5. If the history looks incomplete (a sell larger than the shares held, a transfer in with no
   cost, or a security with no trade price), the page lists those securities so the user can
   import older files or fix prices with the manual holdings form (a hand-entered snapshot of a
   later date wins as the newest).
6. Undo removes the batch's investment transactions and rebuilds the derived holdings.

## Data changes
- `InvestmentTransaction`: an import fingerprint for rows that aren't from Plaid. Keep the
  unique (account, plaid_investment_transaction_id) constraint and use a synthetic
  `import:<sha256 of brokerage, date, settlement date, symbol, quantity, price, amount, type>`
  key (wealth-sleuth's dedup hash, settlement date included so Disnat's same-day dividends
  don't collapse), plus a nullable FK to the `ImportBatch` for undo. Migration (write-migration).
- Normalised types: the existing `InvestmentType` (buy, sell, cash, fee, transfer, cancel) plus
  Plaid-style subtypes (dividend, interest, contribution, deposit, withdrawal, tax, split,
  spinoff). A corporate-action row with no cash amount is a share-count change.
- `HoldingSnapshot`: nullable `book_cost` (money) and a third `source`, `derived`.
- `ImportBatch`: a kind (transactions or investment activity) and staging rows for activity:
  a new `PendingInvestmentRow` (OwnedModel, batch FK, parsed fields, raw row text encrypted,
  purged on confirm, discard or the 7-day purge like `ImportRow`).
- `Security`: imported securities go through `manual_security` matching, with wealth-sleuth's
  symbol normalisation when comparing (`.TO`, Disnat's `-C` and `-U` suffixes dropped) and its
  name cleaning (Disnat's "- TRSF ..." and account-identifier fragments removed). Asset class
  from the name: "ETF"/"TRUST" → ETF, else equity; "CDR" noted on the name. Wealthsimple's
  `CASH` ticker is the Global X high-interest ETF, not cash.
- A spinoff table in code (`TRP` → `SOBO`, 2024-10-01, 0.2 per share, 9% of cost moves), as in
  wealth-sleuth's `spinoffs.py`; new events are added there.
- Runtime dependency: `openpyxl` (pure Python) for Disnat `.xlsx`, read from memory. Qtrade's
  `.xls` is an HTML table, read with the standard library's `html.parser`. No pandas or lxml.

## Touches
- `apps/imports/parsers/` (new `activity.py` with the three layouts, file sniffing for HTML and
  Excel), `apps/imports/models.py`, `services.py`, `views.py`, review templates
- `apps/imports/parsers/wealthsimple.py` (the older cash-movement layouts stay as they are)
- `apps/banking/models.py` (fingerprint, batch FK, book_cost, derived source),
  `apps/banking/services.py`, new `apps/banking/derive.py` (the replay), `views.py`,
  `templates/banking/account_detail.html`
- `apps/planning/contributions.py` (imported contribution and withdrawal rows; test the
  ledger-vs-transactions rule per account)
- `apps/ai/prompt_data.py` (no new data; leak test that imported names never reach a prompt)
- `requirements.txt` (openpyxl), tests for each parser, the replay, confirm/undo, cross-user
  URLs; docs

## Risks and conflicts
- **Decision "CIBC and Wealthsimple parsers, multi-file review" (2026-10-23)** skips
  Wealthsimple buys and sells. This feature replaces that for the activity-export layouts only:
  their rows go to the investment ledger, not to budget transactions. The older Wealthsimple
  cash-movement CSV layouts keep working as today. Logged as a decision with your approval.
- **Decision "Holdings without Plaid" / "Manual holdings"**: Plaid's holdings still win
  (derivation is off when the item's holdings status is ok, as manual entry is). A derived
  snapshot and a manual one on the same date: the later save replaces the day; the newest date
  wins in allocation.
- **Layouts unverified.** Column names come from wealth-sleuth's parsers (Wealthsimple
  `effective_date, activity_type, activity_sub_type, symbol, name, quantity, unit_price,
  commission, net_cash_amount, currency, settlement_date`; Qtrade `Entry Date, Settlement Date,
  Action, Symbol, Description, Qty, Price, Comm., Net Amount`; Disnat `Trade Date, Settlement
  Date, Transaction Type, Symbol, Description, Quantity, Price, Price Currency, Account
  Currency, Commission Paid, Settlement Amount`), not from real files. Fake-data header rows
  from you would confirm them, as for the earlier parsers.
- **Incomplete history** gives wrong quantities and costs. The replay never invents shares:
  negative quantities and missing prices are reported, not hidden.
- **No live prices.** A derived holding is worth its last trade price, so it goes stale like a
  manual one. Always show the date; never revalue from the balance.
- **Disnat quirks** (from wealth-sleuth's tests): non-trade rows repeat the position size in
  the quantity column (ignore it unless buy, sell or transfer); a currency per row (CAD and USD
  in one account) means a row's currency can differ from the account's, which the
  transactions-import currency check refuses. Investment rows keep their own currency (as
  Plaid's do), so the check doesn't apply to them.
- **Privacy:** descriptions and names go through `strip_identifiers` plus the Disnat account-ID
  cleanup; files are parsed in memory and never stored; nothing goes to the LLM; the 4 MB and
  3,000-row caps apply; an Excel file is opened read-only from bytes, with formulas read as
  values. A legacy binary `.xls` (not HTML) is refused with a message.
- **Contribution room**: an account's ledger takes over from its budget transactions from the
  ledger's first row (`contributions.movements`). Importing activity into an account whose
  contributions came from imported cash CSVs moves it to the ledger; test that nothing counts
  twice.
- Vercel bundle size: openpyxl is about 4 MB installed; within limits.

## Out of scope
- Live or historical market prices, FX history beyond the existing Bank of Canada rates.
- Time-weighted return, XIRR, best/worst performer records and price charts (the "Investment
  returns tracking" item in Milestone 7 builds on this ledger).
- Security fundamentals (sector, country, market cap) from yfinance.
- wealth-sleuth's folder-based discovery, file manifest and `holdings.md` file: here files are
  uploaded one at a time through the import review and never stored.
- CIBC holdings import (its own Milestone 7 item, still waiting for a sample).
- Plaid-linked accounts whose holdings Plaid already provides.
