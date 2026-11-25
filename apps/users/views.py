from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_not_required
from django.core.exceptions import ValidationError
from django.http import Http404, StreamingHttpResponse
from django.shortcuts import redirect, render
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.cache import never_cache
from django.views.generic import FormView, TemplateView

from apps.ai import data_rules
from apps.ai.models import AISettings
from apps.core import ratelimit
from apps.core.audit import Actor
from apps.plaid_sync.models import PlaidItem
from apps.planning.forms import FhsaSettingsForm

from . import deletion, export, onboarding, services
from .adapters import INVITE_SESSION_KEY
from .forms import DeleteAccountForm


def privacy_context():
    """What the privacy note needs: the AI lists, word for word as the AI settings page shows
    them."""
    return {
        "allowed": data_rules.ALLOWED,
        "never": data_rules.NEVER,
        "no_training": data_rules.NO_TRAINING,
    }


@login_not_required
def accept_invite(request, code):
    """Opens signup for this session if the invite is usable (the code itself is not kept),
    and shows the privacy note before the sign-up form."""
    invite = services.find_usable_invite(code)
    if invite is None:
        return render(request, "users/invite_invalid.html", status=404)
    request.session[INVITE_SESSION_KEY] = str(invite.pk)
    context = {"invite": invite, **privacy_context()}
    return render(request, "users/invite_welcome.html", context)


@method_decorator(login_not_required, name="dispatch")
class SignupPending(TemplateView):
    """Where a pending sign-up lands after confirming its email, and on any sign-in before a
    superuser approves it. Static, so it says nothing about any address."""

    template_name = "users/signup_pending.html"


@method_decorator([login_not_required, never_cache], name="dispatch")
class SignupReview(View):
    """`/signup/review/<signed token>/`, from the email every active superuser gets once a
    pending sign-up confirms its address. No sign-in: the signed link (7 days, single-use
    because it carries the approval value it was made for, and only while the admin it was
    sent to is still a reviewer) is the permission. GET only
    shows the address and sign-up time; only the Approve or Decline POST decides, so a mail
    client's link preview can't. Rate limited per IP and never cached. A bad or expired link
    gets the plain 404; a decided one says so, and only "approved" or "no longer waiting"."""

    template_name = "users/signup_review.html"

    def dispatch(self, request, token):
        if not ratelimit.allow(request, "signup_review"):
            return ratelimit.too_many(request)
        read = services.read_review_token(token)
        if read is None:
            raise Http404
        self.user_id, signed_approval, self.admin_id = read
        if services.reviewer_by_id(self.admin_id) is None:
            # Sent to someone who is no longer a reviewer (demoted or deactivated): dead.
            raise Http404
        self.user = services.signup_by_id(self.user_id)
        if self.user is None or self.user.approval != signed_approval:
            return self.decided()
        return super().dispatch(request, token)

    def decided(self):
        """The link's sign-up was decided already: approved, or gone (declined, purged)."""
        approved = self.user is not None and self.user.approval == "approved"
        state = "already_approved" if approved else "gone"
        return render(self.request, self.template_name, {"state": state})

    def get(self, request, token):
        return render(request, self.template_name, {"state": "pending", "signup": self.user})

    def post(self, request, token):
        decision = request.POST.get("decision")
        email = self.user.email
        if decision == "approve":
            done = services.approve_signup(request, self.user_id, admin_id=self.admin_id)
        elif decision == "decline":
            done = services.decline_signup(request, self.user_id)
        else:
            context = {"state": "pending", "signup": self.user}
            return render(request, self.template_name, context, status=400)
        if done is None:
            # Another reviewer decided between this page loading and the button.
            self.user = services.signup_by_id(self.user_id)
            return self.decided()
        state = "approved" if decision == "approve" else "declined"
        return render(request, self.template_name, {"state": state, "signup_email": email})


@method_decorator(login_not_required, name="dispatch")
class PrivacyNote(TemplateView):
    """What's encrypted, what the person running the app could read, what the AI sees, and
    how to export or delete. Public, so it can be read before signing up; it shows nothing
    about any user."""

    template_name = "users/privacy.html"

    def get_context_data(self, **kwargs):
        return super().get_context_data(**kwargs) | privacy_context()


TERM_MODE_ON = "Term mode is on."
TERM_MODE_OFF = "Term mode is off. Your terms are kept for when you turn it back on."


class SettingsPage(TemplateView):
    """The hub for set-up-once things, as groups of links (Preferences, Organize, Assistant,
    Security, Your data, Getting started). Shows request.user's own settings only."""

    template_name = "users/settings.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["settings"] = services.settings_for(self.request.user)
        context["checklist"] = onboarding.checklist(self.request.user)
        context["ai_on"] = (
            AISettings.objects.for_user(self.request.user).filter(enabled=True).exists()
        )
        return context


CHECKLIST_HIDDEN = "Checklist hidden. You can bring it back from Settings."
CHECKLIST_SHOWN = "The getting-started checklist is back on Home."


class ChecklistToggle(View):
    """POST `checklist=hide` or `show`. Only ever changes request.user's settings."""

    def post(self, request):
        hide = request.POST.get("checklist") == "hide"
        services.set_checklist_dismissed(Actor.for_user(request.user), hide)
        messages.success(request, CHECKLIST_HIDDEN if hide else CHECKLIST_SHOWN)
        return redirect("home")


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
CODE_SPENT = "Your code was used up: use a fresh one when you try again."


class DataPage(TemplateView):
    """Your data: download everything, or delete everything."""

    template_name = "users/data.html"


TOO_MANY_EXPORTS = "You've downloaded your data several times this hour. Try again later."


class DataExport(View):
    """POST streams request.user's data as a zip of CSV files (users/export.py), built from
    their own rows only and never written to disk. Audited, and limited per user
    (ACCOUNT_RATE_LIMITS["data_export"]): an export reads and decrypts everything."""

    def post(self, request):
        if not ratelimit.allow(request, "data_export"):
            messages.error(request, TOO_MANY_EXPORTS)
            return redirect("your_data")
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
            if form.needs_code:
                # Plaid went away between the check and the revoke: the code is spent.
                form.add_error(None, CODE_SPENT)
            return self.form_invalid(form)
        logout(self.request)
        messages.success(self.request, ACCOUNT_DELETED)
        return redirect("account_login")
