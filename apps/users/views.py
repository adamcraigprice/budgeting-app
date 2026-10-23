from django.contrib.auth.decorators import login_not_required
from django.shortcuts import redirect, render

from . import services
from .adapters import INVITE_SESSION_KEY


@login_not_required
def accept_invite(request, code):
    """Opens signup for this session if the invite is usable; the code itself is not kept."""
    invite = services.find_usable_invite(code)
    if invite is None:
        return render(request, "users/invite_invalid.html", status=404)
    request.session[INVITE_SESSION_KEY] = str(invite.pk)
    return redirect("account_signup")
