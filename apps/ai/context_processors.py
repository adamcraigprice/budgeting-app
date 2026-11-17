from . import proposals, services, suggestions

# Pages with no assistant panel: the chat pages hold the chat already (one `#chat-panel` a
# page), and the Plaid Link pages run under their own CSP.
NO_DOCK_PREFIX = "/ai/chat/"
NO_DOCK_URL_NAMES = frozenset({"plaid_link", "plaid_reconnect"})


def waiting_count(user):
    """What the Assistant item's count shows: request.user's proposals still waiting (not past
    their expiry window) plus their pending category suggestions. Two count queries."""
    return proposals.waiting(user).count() + suggestions.pending(user).count()


def assistant(request):
    """For base.html: `dock`, whether this page gets the Ask button and the assistant panel
    (signed in, AI on, not a chat or Plaid Link page), and `assistant_waiting`, the
    Assistant item's count (None with AI off, when no count is shown). The panel is told
    which page it's on by `nav.page`, a key from `core.navigation`, never by anything the
    page shows. One query per page with AI off, three with it on."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {"dock": False, "assistant_waiting": None}
    if not services.settings_for(user).enabled:
        return {"dock": False, "assistant_waiting": None}
    match = getattr(request, "resolver_match", None)
    dock = not (
        request.path.startswith(NO_DOCK_PREFIX)
        or (match is not None and match.url_name in NO_DOCK_URL_NAMES)
    )
    return {"dock": dock, "assistant_waiting": waiting_count(user)}
