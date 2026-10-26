from datetime import date

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.views.generic import DeleteView, DetailView, FormView, TemplateView, UpdateView
from django.views.generic.detail import SingleObjectMixin

from apps.core.audit import Actor
from apps.core.views import OwnedObjectMixin

from . import funds, rollover, services, summary
from .forms import BudgetForm, FundAdjustForm, FundForm
from .models import Budget, SinkingFund
from .periods import Period, Span


class BudgetOverview(TemplateView):
    """`?view=daily|weekly|monthly&date=YYYY-MM-DD`: the period holding that date (today by
    default), every budget active in it, converted to that period length."""

    template_name = "budgets/overview.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        period = self.request.GET.get("view")
        if period not in Period.values:
            period = Period.MONTHLY
        try:
            day = date.fromisoformat(self.request.GET.get("date", ""))
        except ValueError:
            day = timezone.localdate()
        span = Span.containing(period, day)
        url = reverse("budget_list")
        # Switching between day, week and month keeps you near the date you're looking at.
        keep = "" if span.relative_name else f"&date={span.start.isoformat()}"
        context.update(
            overview=summary.overview(self.request.user, span),
            span=span,
            views=[(value, label, f"{url}?view={value}{keep}") for value, label in Period.choices],
            previous_url=f"{url}?view={period}&date={span.previous().start.isoformat()}",
            next_url=f"{url}?view={period}&date={span.next().start.isoformat()}",
            current_url=None if span.relative_name else f"{url}?view={period}",
            current_name=Span.containing(period, timezone.localdate()).relative_name,
            has_budgets=Budget.objects.for_user(self.request.user).exists(),
            today=rollover.today_for(self.request.user),
        )
        return context


class BudgetFormMixin:
    form_class = BudgetForm
    template_name = "budgets/budget_form.html"

    def form_valid(self, form):
        try:
            budget = self.save(form)
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(self.request, f"Saved the {budget.category} budget.")
        return redirect(f"{reverse('budget_list')}?view={budget.period}")


class BudgetCreate(BudgetFormMixin, FormView):
    def get_form_kwargs(self):
        user = self.request.user
        return {**super().get_form_kwargs(), "user": user, "instance": Budget(user=user)}

    def save(self, form):
        return services.create_budget(Actor.for_user(self.request.user), **form.model_data())


class BudgetUpdate(OwnedObjectMixin, BudgetFormMixin, UpdateView):
    model = Budget

    def save(self, form):
        return services.update_budget(
            Actor.for_user(self.request.user), self.object, **form.model_data()
        )


class BudgetDelete(OwnedObjectMixin, DeleteView):
    model = Budget
    template_name = "budgets/budget_confirm_delete.html"

    def form_valid(self, form):
        services.delete_budget(Actor.for_user(self.request.user), self.object)
        messages.success(self.request, f"Deleted the {self.object.category} budget.")
        return redirect("budget_list")


class FundList(TemplateView):
    """Every sinking fund of the user with its status; archived ones last."""

    template_name = "budgets/fund_list.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        book = funds.book_for(self.request.user)
        context.update(
            book=book,
            month_total=book.month_total(Span.containing(Period.MONTHLY, book.today)),
        )
        return context


class FundCreate(FormView):
    form_class = FundForm
    template_name = "budgets/fund_form.html"

    def get_form_kwargs(self):
        user = self.request.user
        return {**super().get_form_kwargs(), "user": user, "instance": SinkingFund(user=user)}

    def form_valid(self, form):
        try:
            fund = services.create_fund(Actor.for_user(self.request.user), **form.model_data())
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(self.request, f"Added {fund.name}.")
        return redirect(fund)


class FundDetail(OwnedObjectMixin, DetailView):
    model = SinkingFund
    template_name = "budgets/fund_detail.html"
    context_object_name = "fund"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        book = funds.book_for(self.request.user)
        status = book.status_of(self.object)
        context.update(
            status=status,
            adjustments=list(reversed(book.adjustments(self.object))),
            add_form=FundAdjustForm(),
        )
        return context


class FundUpdate(OwnedObjectMixin, UpdateView):
    model = SinkingFund
    form_class = FundForm
    template_name = "budgets/fund_form.html"

    def form_valid(self, form):
        try:
            fund = services.update_fund(
                Actor.for_user(self.request.user), self.object, **form.model_data()
            )
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(self.request, f"Saved {fund.name}.")
        return redirect(fund)


class FundAdjust(OwnedObjectMixin, SingleObjectMixin, FormView):
    """Add to fund (`direction` "add") or Take out ("take_out") for a fund with no linked
    account. GET shows the form on its own page."""

    model = SinkingFund
    form_class = FundAdjustForm
    template_name = "budgets/fund_adjust.html"
    direction = "add"
    context_object_name = "fund"

    def dispatch(self, request, *args, **kwargs):
        self.object = self.get_object()
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["direction"] = self.direction
        return context

    def form_valid(self, form):
        amount = form.cleaned_data["amount"]
        signed = amount if self.direction == "add" else -amount
        try:
            services.adjust_fund(
                Actor.for_user(self.request.user), self.object, signed, form.cleaned_data["date"]
            )
        except ValidationError as error:
            if hasattr(error, "error_dict"):
                for name, errors in error.error_dict.items():
                    form.add_error(name if name in form.fields else None, errors)
            else:
                form.add_error(None, error)
            return self.form_invalid(form)
        verb = "Added" if self.direction == "add" else "Took out"
        prep = "to" if self.direction == "add" else "of"
        messages.success(self.request, f"{verb} ${amount:,.2f} {prep} {self.object.name}.")
        return redirect(self.object)


class FundArchive(OwnedObjectMixin, DetailView):
    """GET confirms, POST toggles: an archived fund counts nowhere but keeps its history."""

    model = SinkingFund
    template_name = "budgets/fund_confirm_archive.html"
    context_object_name = "fund"

    def post(self, request, *args, **kwargs):
        fund = self.get_object()
        services.set_fund_archived(Actor.for_user(request.user), fund, not fund.archived)
        verb = "Archived" if fund.archived else "Restored"
        messages.success(request, f"{verb} {fund.name}.")
        return redirect("fund_list") if fund.archived else redirect(fund)


class FundDelete(OwnedObjectMixin, DeleteView):
    model = SinkingFund
    template_name = "budgets/fund_confirm_delete.html"
    context_object_name = "fund"

    def form_valid(self, form):
        services.delete_fund(Actor.for_user(self.request.user), self.object)
        messages.success(self.request, f"Deleted {self.object.name}.")
        return redirect("fund_list")
