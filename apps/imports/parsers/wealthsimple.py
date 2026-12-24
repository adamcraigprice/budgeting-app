"""Wealthsimple CSV exports (the CSV beside each monthly statement). The layouts come from
Wealthsimple's documented export format and haven't yet been checked against a real file (see
docs/progress.md). The balance column gives the closing balance offered on the review.
"""

from .base import CSVLayout

# Buys and sells only move money between cash and a security inside the account, so they aren't
# imported until holdings arrive (Milestone 2). Contributions, withdrawals, dividends, interest
# and fees are.
TRADES = frozenset({"BUY", "SELL"})

# date,transaction,description,amount,balance
# 2026-10-01,SPEND,Pizza Nova,-45.67,1954.33
WEALTHSIMPLE_CASH = CSVLayout(
    name="wealthsimple_cash",
    bank="Wealthsimple",
    header=("date", "transaction", "description", "amount", "balance"),
    date_column="date",
    amount_column="amount",
    description_column="description",
    date_format="%Y-%m-%d",
    type_column="transaction",
    skip_types=TRADES,
    balance_column="balance",
)

# date,transaction,description,amount,balance,currency
# 2026-10-02,DIV,XEQT - iShares Core Equity ETF Portfolio: Cash dividend,12.34,512.34,CAD
WEALTHSIMPLE_INVESTMENT = CSVLayout(
    name="wealthsimple_investment",
    bank="Wealthsimple",
    header=("date", "transaction", "description", "amount", "balance", "currency"),
    date_column="date",
    amount_column="amount",
    description_column="description",
    date_format="%Y-%m-%d",
    type_column="transaction",
    skip_types=TRADES,
    currency_column="currency",
    balance_column="balance",
)
