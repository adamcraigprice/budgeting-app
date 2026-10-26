from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.shortcuts import redirect, render
from django.views import View
from django.views.generic import TemplateView

from apps.core.audit import Actor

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


TERM_MODE_ON = "Term mode is on."
TERM_MODE_OFF = "Term mode is off. Your terms are kept for when you turn it back on."


class SettingsPage(TemplateView):
    """The app's settings for request.user: term mode for now."""

    template_name = "users/settings.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["settings"] = services.settings_for(self.request.user)
        return context


class TermModeToggle(View):
    """POST `term_mode=on` or `off`. Only ever changes request.user's settings; off keeps the
    terms and their items, so turning it back on shows them again."""

    def post(self, request):
        on = request.POST.get("term_mode") == "on"
        services.set_term_mode(Actor.for_user(request.user), on)
        messages.success(request, TERM_MODE_ON if on else TERM_MODE_OFF)
        return redirect("terms" if on else "settings")
