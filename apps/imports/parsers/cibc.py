"""CIBC CSV exports. The layouts come from CIBC's documented export format and haven't yet been
checked against a real file (see docs/progress.md).

Neither has a header row: each line is date, description, debit (money out), credit (money in),
and credit card lines end with the masked card number.
"""

from .base import DebitCreditLayout
from .details import CREDIT_CARD

# 2026-10-01,Point of Sale - Interac RETAIL PURCHASE 000001234567 PIZZA NOVA,45.67,
CIBC_BANK = DebitCreditLayout(name="cibc_bank", bank="CIBC")

# 2026-10-01,PIZZA NOVA TORONTO ON,45.67,,4500********1234
# Purchases are debits and payments credits, so no sign flip is needed.
CIBC_CREDIT_CARD = DebitCreditLayout(
    name="cibc_credit_card", bank="CIBC", extra_column=True, account_type=CREDIT_CARD
)
