from .models import PlaidItem, needs_reconnect


def reconnect_banner(request):
    """The signed-in user's linked institutions that need reconnecting, for base.html's banner.
    One query per page."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {"reconnect_items": []}
    items = PlaidItem.objects.for_user(user).filter(needs_reconnect()).order_by("institution_name")
    return {"reconnect_items": list(items)}
