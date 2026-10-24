"""Reading e-transfer labels: a user's `MerchantLabel` ("Rent") replaces the merchant of every
transfer to or from that person. The person is matched by a blind index of the counterparty's
name (`imports.cleaning.counterparty`), so the name itself is never stored in plaintext. Writes
live in services.py."""

from apps.core import crypto
from apps.imports.cleaning import PERSON_TRANSFER_MERCHANTS, counterparty

from .models import MerchantLabel

PURPOSE = "transaction.counterparty"


def counterparty_hash(raw_description):
    """Blind index of the counterparty named in an e-transfer's bank text, or "" when the row
    isn't a transfer between people or names no one."""
    name = counterparty(raw_description or "")
    return crypto.blind_index(name, PURPOSE) if name else ""


def is_default_merchant(merchant_name):
    """The merchant is still the "E-transfer (sent)"-style wording a label replaces."""
    return merchant_name in PERSON_TRANSFER_MERCHANTS


class LabelBook:
    """The user's labels, loaded once, for an import or a sync page."""

    def __init__(self, user):
        self.labels = dict(
            MerchantLabel.objects.filter(user=user).values_list("counterparty_hash", "label")
        )

    def merchant(self, raw_description, merchant_name):
        """The label for this row's counterparty if it has one and the merchant is still the
        default wording, else `merchant_name`."""
        if not self.labels or not is_default_merchant(merchant_name):
            return merchant_name
        return self.labels.get(counterparty_hash(raw_description), merchant_name)


def label_for(user, chash):
    """The label text for one counterparty hash, or None."""
    if not chash:
        return None
    return (
        MerchantLabel.objects.filter(user=user, counterparty_hash=chash)
        .values_list("label", flat=True)
        .first()
    )
