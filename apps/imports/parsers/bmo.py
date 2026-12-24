"""BMO CSV exports. The layouts come from BMO's documented export format and haven't yet been
checked against a real file (see docs/progress.md).

Both start with a "Following data is valid as of ..." line and blank lines before the header.
"""

from .base import CSVLayout
from .details import CREDIT_CARD

# "First Bank Card" is the debit card, shared by every account it opens, so it says nothing about
# which account this is and is never read.
# First Bank Card,Transaction Type,Date Posted, Transaction Amount,Description
# 'XXXXXXXXXXXXXXXX',DEBIT,20261002,-45.67,[DN]PIZZA NOVA #123
BMO_BANK = CSVLayout(
    name="bmo_bank",
    bank="BMO",
    header=(
        "first bank card",
        "transaction type",
        "date posted",
        "transaction amount",
        "description",
    ),
    date_column="date posted",
    amount_column="transaction amount",
    description_column="description",
)

# Item #,Card #,Transaction Date,Posting Date,Transaction Amount,Description
# 1,'XXXXXXXXXXXXXXXX',20261001,20261002,45.67,PIZZA NOVA TORONTO ON
# Purchases are positive and payments negative, so the sign flips.
BMO_CREDIT_CARD = CSVLayout(
    name="bmo_credit_card",
    bank="BMO",
    header=(
        "item #",
        "card #",
        "transaction date",
        "posting date",
        "transaction amount",
        "description",
    ),
    date_column="transaction date",
    amount_column="transaction amount",
    description_column="description",
    flip_sign=True,
    number_column="card #",
    account_type=CREDIT_CARD,
)
