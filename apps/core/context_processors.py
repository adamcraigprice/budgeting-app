from apps.users.services import term_mode_on

from . import navigation


def _flags(user):
    """The navigation flags that are on for this user."""
    return frozenset({"term_mode"} if term_mode_on(user) else ())


def layout(request):
    """What base.html needs on every page: the sidebar's sections and the current section's
    tabs (signed-in only), and the theme."""
    user = getattr(request, "user", None)
    signed_in = user is not None and user.is_authenticated
    return {
        "nav": navigation.layout_for(request.path, _flags(user)) if signed_in else None,
        "theme": navigation.theme_of(request),
        "themes": navigation.THEMES,
    }
