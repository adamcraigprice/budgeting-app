from datetime import date

from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.views.generic import DeleteView, FormView, TemplateView, UpdateView

from apps.budgets.periods import Period, Span
from apps.core.audit import Actor
from apps.core.views import OwnedObjectMixin

from . import services
from .forms import IncomePeriodForm, RecurringExpenseForm
from .models import IncomePeriod, RecurringExpense
from .plan import Planner


def _month(value):
    """`YYYY-MM` as the first of that month, or None."""
    try:
        return date.fromisoformat(f"{value}-01")
    except (TypeError, ValueError):
        return None


class MonthlyPlan(TemplateView):
    """`?month=YYYY-MM` (this month by default): income and recurring expenses paid that month,
    budgets on top, what's left over, and the cash flow for 12 months from it."""

    template_name = "planning/plan.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        today = timezone.localdate()
        span = Span.containing(Period.MONTHLY, _month(self.request.GET.get("month")) or today)
        planner = Planner(self.request.user)
        url = reverse("plan")
        context.update(
            plan=planner.month(span.start),
            cash_flow=planner.cash_flow(span.start),
            span=span,
            previous_url=f"{url}?month={span.previous().start:%Y-%m}",
            next_url=f"{url}?month={span.next().start:%Y-%m}",
            current_url=None if span.relative_name else url,
            budgets_url=f"{reverse('budget_list')}?view=monthly&date={span.start.isoformat()}",
            has_items=bool(planner.incomes or planner.expenses),
        )
        return context


class PlanItems(TemplateView):
    """Every income period and recurring expense, ended ones too."""

    template_name = "planning/items.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        planner = Planner(self.request.user)
        context.update(incomes=planner.incomes, expenses=planner.expenses)
        return context


class ItemFormMixin:
    """Create and edit views for one planning model; subclasses set `noun` and the services."""

    template_name = "planning/item_form.html"

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs), "noun": self.noun}

    def form_valid(self, form):
        try:
            item = self.save(form)
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(self.request, f"Saved {item.label}.")
        return redirect("plan_items")


class CreateMixin(ItemFormMixin):
    def get_form_kwargs(self):
        user = self.request.user
        return {**super().get_form_kwargs(), "user": user, "instance": self.model(user=user)}

    def save(self, form):
        return self.create_item(Actor.for_user(self.request.user), **form.model_data())


class UpdateMixin(OwnedObjectMixin, ItemFormMixin):
    def save(self, form):
        return self.update_item(Actor.for_user(self.request.user), self.object, **form.model_data())


class DeleteMixin(OwnedObjectMixin):
    template_name = "planning/item_confirm_delete.html"

    def get_form_class(self):
        return forms.Form  # the confirm button only, not the model form

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs), "noun": self.noun}

    def form_valid(self, form):
        self.delete_item(Actor.for_user(self.request.user), self.object)
        messages.success(self.request, f"Deleted {self.object.label}.")
        return redirect("plan_items")


class IncomeViews:
    model = IncomePeriod
    form_class = IncomePeriodForm
    noun = "income"
    create_item = staticmethod(services.create_income)
    update_item = staticmethod(services.update_income)
    delete_item = staticmethod(services.delete_income)


class ExpenseViews:
    model = RecurringExpense
    form_class = RecurringExpenseForm
    noun = "recurring expense"
    create_item = staticmethod(services.create_expense)
    update_item = staticmethod(services.update_expense)
    delete_item = staticmethod(services.delete_expense)


class IncomeCreate(IncomeViews, CreateMixin, FormView):
    pass


class IncomeUpdate(IncomeViews, UpdateMixin, UpdateView):
    pass


class IncomeDelete(IncomeViews, DeleteMixin, DeleteView):
    pass


class ExpenseCreate(ExpenseViews, CreateMixin, FormView):
    pass


class ExpenseUpdate(ExpenseViews, UpdateMixin, UpdateView):
    pass


class ExpenseDelete(ExpenseViews, DeleteMixin, DeleteView):
    pass
