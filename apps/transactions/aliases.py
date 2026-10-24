"""Reading merchant aliases: a tidier name the user accepted for a merchant (from an AI
suggestion) replaces that cleaned merchant name on later imported and synced rows. Writes live
in services.py."""

from .models import MerchantAlias, merchant_key


class AliasBook:
    """The user's aliases, loaded once, for an import or a sync page."""

    def __init__(self, user):
        self.names = dict(
            MerchantAlias.objects.filter(user=user).values_list("merchant_key", "name")
        )

    def merchant(self, merchant_name):
        """The accepted tidier name for this merchant, else `merchant_name`."""
        if not self.names:
            return merchant_name
        return self.names.get(merchant_key(merchant_name), merchant_name)
