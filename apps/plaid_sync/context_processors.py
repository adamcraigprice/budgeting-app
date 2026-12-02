from .models import PlaidItem, needs_reconnect, not_updating


def reconnect_banner(request):
    """The signed-in user's linked institutions that need reconnecting, and those Plaid has
    stopped updating from the bank (when they don't need reconnecting), for base.html's
    banners. One query per page."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {"reconnect_items": [], "not_updating_items": []}
    items = list(
        PlaidItem.objects.for_user(user)
        .filter(needs_reconnect() | not_updating())
        .order_by("institution_name")
    )
    reconnect = [item for item in items if item.reconnect_reason]
    return {
        "reconnect_items": reconnect,
        "not_updating_items": [item for item in items if item not in reconnect],
    }
