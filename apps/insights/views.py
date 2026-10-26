from datetime import date

from django.urls import reverse
from django.utils import timezone
from django.views.generic import TemplateView
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.banking import networth
from apps.budgets import rollover
from apps.plaid_sync.models import PlaidItem
from apps.planning import contributions, recurring

from . import charts
from .serializers import (
    AllocationSerializer,
    CategoryBreakdownSerializer,
    IncomeExpensesSerializer,
    NetWorthSerializer,
    SpendingOverTimeSerializer,
)


def parse_month(value):
    """The month span for "YYYY-MM", or None if it isn't one (or is too far out to page
    through, since the charts look back 12 months)."""
    try:
        day = date.fromisoformat(f"{value}-01")
    except (TypeError, ValueError):
        return None
    return charts.month_containing(day) if 1900 <= day.year <= 2999 else None


class Dashboard(TemplateView):
    """`?month=YYYY-MM` (this month by default): spending by category that month, and spending
    and income for the 12 months ending with it. The charts fetch the same numbers from the
    API views below; the tables under them work without JS."""

    template_name = "insights/dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        this_month = charts.month_containing(timezone.localdate())
        span = parse_month(self.request.GET.get("month")) or this_month
        url = reverse("home")
        month = f"{span.start:%Y-%m}"
        breakdown = charts.category_breakdown(user, span)
        over_time = charts.spending_over_time(user, span)
        income = charts.income_vs_expenses(user, span)
        context.update(
            span=span,
            is_this_month=span == this_month,
            previous_url=f"{url}?month={span.previous().start:%Y-%m}",
            next_url=f"{url}?month={span.next().start:%Y-%m}",
            this_month_url=url,
            breakdown=breakdown,
            over_time=over_time,
            over_time_rows=_rows_by_month(over_time.spans, over_time.series),
            income=income,
            income_rows=list(
                zip(income.spans, income.income, income.expenses, income.net, strict=True)
            ),
            api_query=f"?month={month}",
            # The page asks for a sync of stale linked banks once it has loaded.
            has_plaid_items=PlaidItem.objects.for_user(user).exists(),
            today=rollover.today_for(user),
            subscriptions=recurring.audit(user, timezone.localdate()),
            room_warnings=contributions.Book(user, timezone.localdate()).warnings,
        )
        return context


class NetWorth(TemplateView):
    """Net worth today (total, by type and by account), its last 12 month-ends, and what the
    investment accounts hold. The charts fetch the same numbers from the API views below."""

    template_name = "insights/net_worth.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        today = timezone.localdate()
        history = networth.over_time(
            user, charts.months_ending(charts.month_containing(today)), today
        )
        context.update(
            summary=networth.summary(user, today),
            history=history,
            history_rows=list(zip(history.spans, history.days, history.net_worth, strict=True)),
            allocation=networth.allocation(user, today),
        )
        return context


def _rows_by_month(spans, series):
    return [(span, [s.amounts[i] for s in series]) for i, span in enumerate(spans)]


class ChartView(APIView):
    """GET `?month=YYYY-MM` (this month by default); answers with the signed-in user's numbers
    only. Unknown months are a 400."""

    serializer_class = None

    def get(self, request):
        value = request.query_params.get("month")
        span = parse_month(value) if value else charts.month_containing(timezone.localdate())
        if span is None:
            raise ValidationError({"month": "Use YYYY-MM."})
        return Response(self.serializer_class(self.compute(request.user, span)).data)


class CategoryBreakdownView(ChartView):
    serializer_class = CategoryBreakdownSerializer

    def compute(self, user, span):
        return charts.category_breakdown(user, span)


class SpendingOverTimeView(ChartView):
    serializer_class = SpendingOverTimeSerializer

    def compute(self, user, span):
        return charts.spending_over_time(user, span)


class IncomeExpensesView(ChartView):
    serializer_class = IncomeExpensesSerializer

    def compute(self, user, span):
        return charts.income_vs_expenses(user, span)


class NetWorthView(ChartView):
    """Net worth at the end of each of the 12 months ending with `?month=` (today for the
    current month)."""

    serializer_class = NetWorthSerializer

    def compute(self, user, span):
        return networth.over_time(user, charts.months_ending(span), timezone.localdate())


class AllocationView(ChartView):
    """The investment accounts' holdings at the end of `?month=` (today for the current month)."""

    serializer_class = AllocationSerializer

    def compute(self, user, span):
        return networth.allocation(user, min(span.end, timezone.localdate()))
