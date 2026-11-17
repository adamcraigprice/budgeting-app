from . import services

# Pages with no assistant panel: the chat pages hold the chat already (one `#chat-panel` a
# page), and the Plaid Link pages run under their own CSP.
NO_DOCK_PREFIX = "/ai/chat/"
NO_DOCK_URL_NAMES = frozenset({"plaid_link", "plaid_reconnect"})


def assistant(request):
    """`dock` for base.html: whether this page gets the Ask button and the assistant panel
    (signed in, AI on, not a chat or Plaid Link page). The panel is told which page it's on
    by `nav.page`, a key from `core.navigation`, never by anything the page shows. One query
    per page."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {"dock": False}
    match = getattr(request, "resolver_match", None)
    if request.path.startswith(NO_DOCK_PREFIX) or (
        match is not None and match.url_name in NO_DOCK_URL_NAMES
    ):
        return {"dock": False}
    return {"dock": services.settings_for(user).enabled}
