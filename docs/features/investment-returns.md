# Feature: Investment returns

## Goal
Show what each investment account (and all of them together) earned on the money put into it:
the gain in dollars and percent, the dividends and interest received, fees and tax withheld, and
an annual money-weighted return (XIRR). Built on the investment ledger from Milestone 12, the
balances and the holdings snapshots. Your choices (2026-11-19): gain plus XIRR, Plaid's cost
basis stored for per-holding gains, shown on the account page, a Returns tab and a chat tool.

## User flow
1. Accounts → Returns lists every active investment account (TFSA, FHSA, RRSP, non-registered):
   since when, value, money put in (net), gain and %, dividends and interest, annual return, and
   a pooled total. An account with nothing to compare says why.
2. An investment account's page has a Returns card (the same figures with the opening value,
   deposits, withdrawals, income and costs, and notes on what was assumed) and a Gain column on
   holdings that have a book cost.
3. The chat can read the same figures with `get_investment_returns` (accounts toolset): a
   pooled total, then each account by type ("TFSA 1", "TFSA 2"), amounts as strings, never a
   name, institution, number or security.

## Data changes
None. `HoldingSnapshot.book_cost` (from Milestone 12) now also holds Plaid's `cost_basis`.

## How the numbers work
- **In CAD**, USD amounts at the Bank of Canada rate for their own date.
- **Value:** the newest balance or holdings snapshot (a balance wins a tie, as it includes cash).
  No market prices, so the numbers move when balances or holdings are updated.
- **Start:** the earliest balance or snapshot when there's more than one value (its amount is the
  opening value; activity up to and including that day is inside it); otherwise the first
  activity, assuming the account was empty before it (a note says so).
- **Money put in and taken out** (flows, after the start and up to the value date):
  ledger cash rows with subtype contribution or deposit (or `is_contribution`) and withdrawal;
  transfers by their cash amount, or shares × price when only shares move (no price: noted and
  left out); splits and spinoffs move nothing. A TFSA, FHSA or RRSP without ledger rows for a
  period uses its transactions' `registered_flow` before the ledger's first row (the rule
  contribution room uses).
- **Inside the return** (shown, not flows): dividends and interest, fee rows (fees and tax).
- **Gain** = value − (opening + deposits − withdrawals); % of that net amount when positive.
- **Annual return:** XIRR from the opening, flows and value, solved by bisection in Decimal
  (−99% to 1,000%), only with 365 days or more of history. The total pools every account's
  flows into one XIRR.
- **Per holding:** value − book cost in the holding's currency (cash rows have none).

## Touches
`apps/banking/returns.py` (new), `apps/banking/views.py` (`InvestmentReturns`, holding gains),
`apps/banking/urls.py`, `apps/core/navigation.py` (Returns tab), `apps/ai/toolsets.py` (page key),
`apps/plaid_sync/client.py` and `investments.py` (cost basis), `apps/ai/prompt_data.py`
(`investment_returns`), `apps/ai/chat.py` and `toolsets.py` (the chat tool),
`templates/banking/returns.html`, `templates/banking/partials/account_returns.html`,
`templates/banking/account_detail.html`.

## Risks and conflicts
- Refines "Investments depth" (2026-10-22), which left returns for later.
- History that starts mid-life (Plaid's 730 days, a partial import) would overstate the gain
  when counted from the first activity, so a second value wins as the start, and the
  first-activity assumption is always noted.
- Rows the type maps call "other" are neither flows nor income.

## Out of scope
- Market prices, time-weighted return, per-period returns (YTD, per year), price charts.
- Realized gains per sale and tax lots (ACB reporting).
