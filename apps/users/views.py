from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_not_required
from django.core.exceptions import ValidationError
from django.http import StreamingHttpResponse
from django.shortcuts import redirect, render
from django.views import View
from django.views.generic import FormView, TemplateView

from apps.core.audit import Actor
from apps.plaid_sync.models import PlaidItem
from apps.planning.forms import FhsaSettingsForm

from . import deletion, export, services
from .adapters import INVITE_SESSION_KEY
from .forms import DeleteAccountForm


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


class FhsaSettings(FormView):
    """The year request.user's first FHSA opened and what they contributed before the app's
    records, for the FHSA room estimate."""

    template_name = "users/fhsa_settings.html"
    form_class = FhsaSettingsForm

    def get_initial(self):
        settings = services.settings_for(self.request.user)
        return {
            "opened_year": settings.fhsa_opened_year,
            "contributed_before": settings.fhsa_contributed_before,
        }

    def form_valid(self, form):
        services.set_fhsa_settings(
            Actor.for_user(self.request.user),
            opened_year=form.cleaned_data["opened_year"],
            contributed_before=form.cleaned_data["contributed_before"],
        )
        messages.success(self.request, "Saved your FHSA details.")
        return redirect("contribution_room")


ACCOUNT_DELETED = "Your account and all of your data were deleted."


class DataPage(TemplateView):
    """Your data: download everything, or delete everything."""

    template_name = "users/data.html"


class DataExport(View):
    """POST streams request.user's data as a zip of CSV files (users/export.py), built from
    their own rows only and never written to disk. Audited."""

    def post(self, request):
        export.record_export(Actor.for_user(request.user))
        response = StreamingHttpResponse(
            export.stream(request.user), content_type="application/zip"
        )
        response["Content-Disposition"] = f'attachment; filename="{export.zip_name()}"'
        response["Cache-Control"] = "no-store"
        return response


class AccountDelete(FormView):
    """Deletes request.user's account and data after their password (and 2FA code when 2FA is
    on). When Plaid can't be reached nothing is deleted and the page says to try again."""

    template_name = "users/account_confirm_delete.html"
    form_class = DeleteAccountForm

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "request": self.request}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["plaid_items"] = PlaidItem.objects.for_user(self.request.user).count()
        return context

    def form_valid(self, form):
        try:
            deletion.delete_account(Actor.for_user(self.request.user))
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        logout(self.request)
        messages.success(self.request, ACCOUNT_DELETED)
        return redirect("account_login")
