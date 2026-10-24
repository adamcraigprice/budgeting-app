from . import navigation


def layout(request):
    """What base.html needs on every page: the sidebar groups (signed-in only) and the theme."""
    user = getattr(request, "user", None)
    signed_in = user is not None and user.is_authenticated
    return {
        "nav": navigation.groups_for(request.path) if signed_in else [],
        "theme": navigation.theme_of(request),
        "themes": navigation.THEMES,
    }
