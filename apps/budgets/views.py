from datetime import date

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.views.generic import DeleteView, FormView, TemplateView, UpdateView

from apps.core.audit import Actor
from apps.core.views import OwnedObjectMixin

from . import rollover, services, summary
from .forms import BudgetForm
from .models import Budget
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
