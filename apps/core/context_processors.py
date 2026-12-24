from apps.users.services import term_mode_on

from . import navigation


def _flags(user):
    """The navigation flags that are on for this user."""
    return frozenset({"term_mode"} if term_mode_on(user) else ())


def layout(request):
    """What base.html needs on every page: the sidebar's sections, the current section's tabs
    and the palette's commands (signed-in only), and the theme."""
    user = getattr(request, "user", None)
    nav = None
    if user is not None and user.is_authenticated:
        flags = _flags(user)
        nav = {
            **navigation.layout_for(request.path, flags),
            "commands": navigation.commands(flags),
        }
    return {
        "nav": nav,
        "theme": navigation.theme_of(request),
        "themes": navigation.THEMES,
    }
