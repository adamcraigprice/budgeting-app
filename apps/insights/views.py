from datetime import date

from django.contrib import messages
from django.http import Http404, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.views import View
from django.views.generic import DetailView, TemplateView
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.banking import networth
from apps.budgets import rollover, summary
from apps.core.audit import Actor
from apps.core.views import OwnedObjectMixin
from apps.plaid_sync.models import PlaidItem
from apps.planning import contributions, recurring
from apps.transactions import oneoffs
from apps.transactions.models import Transaction
from apps.transactions.views import safe_next
from apps.users import onboarding

from . import cards, charts, checkins, home, trends
from . import today as today_page
from .models import CardKind, CheckIn, CheckInKind
from .serializers import (
    AllocationSerializer,
    CategoryBreakdownSerializer,
    IncomeExpensesSerializer,
    MonthOverMonthSerializer,
    NetWorthSerializer,
    ProjectionSerializer,
    SavingsRateSerializer,
    SpendingOverTimeSerializer,
    TopMerchantsSerializer,
    WeekOverWeekSerializer,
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
    """Home. How today looks in a sentence or two, a question box, today's key numbers (safe to
    spend, spent against budgets, the month-end projection, net worth), the "Needs you" list,
    what's coming up, the latest transactions, the top insight cards, and spending by category
    for `?month=YYYY-MM` (this month by default). The chart fetches the same numbers
    from the API view below; the table under it works without JS."""

    template_name = "insights/dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        today = timezone.localdate()
        this_month = charts.month_containing(today)
        span = parse_month(self.request.GET.get("month")) or this_month
        url = reverse("home")
        subscriptions = recurring.audit(user, today)
        room_warnings = contributions.Book(user, today).warnings
        projection = trends.projection(user, this_month, today)
        insights = cards.insights_for(
            user, today, audit=subscriptions, warnings=room_warnings, projection=projection
        )
        safe = rollover.today_for(user, today)
        budgets = summary.overview(user, this_month)
        coming = today_page.coming_up(user, today, subscriptions)
        recent = today_page.recent(user)
        headline, lines = today_page.brief(today, safe, budgets, coming)
        if not recent and not budgets.rows:
            headline = today_page.WELCOME
        context.update(
            date=today,
            headline=headline,
            brief=lines,
            questions=today_page.questions(budgets, coming),
            coming=coming,
            recent=recent,
            span=span,
            is_this_month=span == this_month,
            previous_url=f"{url}?month={span.previous().start:%Y-%m}",
            next_url=f"{url}?month={span.next().start:%Y-%m}",
            this_month_url=url,
            breakdown=charts.category_breakdown(user, span),
            api_query=f"?month={span.start:%Y-%m}",
            # The page asks for a sync of stale linked banks once it has loaded.
            has_plaid_items=PlaidItem.objects.for_user(user).exists(),
            # Key numbers: always today's, whichever month the chart shows.
            today=safe,
            budgets=budgets,
            projection=projection,
            net_worth=networth.summary(user, today),
            needs=home.needs(user, today, audit=subscriptions, warnings=room_warnings),
            insights=insights,
            top_cards=home.top_cards(insights),
            checklist=onboarding.checklist(user),
        )
        return context


# --- Insight cards and check-ins ---


class InsightsPage(TemplateView):
    """Every insight card that applies today (the dismissed ones folded away), the monthly
    summaries and the weekly check-ins, newest first."""

    template_name = "insights/insights.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        context.update(
            insights=cards.insights_for(user, timezone.localdate()),
            summaries=list(CheckIn.objects.for_user(user).filter(kind=CheckInKind.MONTHLY)),
            checkins=list(CheckIn.objects.for_user(user).filter(kind=CheckInKind.WEEKLY)),
        )
        return context


class DismissCard(View):
    """POST `kind` and `key`: hides that card of request.user's for its period. The card is
    found again in the user's own numbers, so nothing else can be dismissed. htmx gets an
    empty answer (the card is swapped out); a plain form goes back to `next`."""

    http_method_names = ["post"]

    def post(self, request):
        kind, key = request.POST.get("kind", ""), request.POST.get("key", "")
        if kind not in CardKind.values:
            raise Http404
        card = cards.find(request.user, kind, key)
        if card is None:
            raise Http404
        cards.dismiss(Actor.for_user(request.user), card)
        if request.htmx:
            return HttpResponse("")
        messages.success(request, "Dismissed. It stays hidden for this period.")
        return redirect(safe_next(request, reverse("insights")))


class CheckInDetail(OwnedObjectMixin, DetailView):
    """A check-in or summary and the numbers it was written from. Opening it marks it read."""

    model = CheckIn
    template_name = "insights/checkin_detail.html"
    context_object_name = "checkin"

    def get_object(self, queryset=None):
        checkin = super().get_object(queryset)
        return checkins.mark_read(Actor.for_user(self.request.user), checkin)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["data"] = data = self.object.numbers_data
        text = self.object.text
        context["other_cards"] = [c for c in data.get("cards", []) if c["text"] not in text]
        return context


class CheckInRead(OwnedObjectMixin, DetailView):
    """GET confirms; POST marks the check-in read, which takes it off the dashboard."""

    model = CheckIn
    template_name = "insights/checkin_confirm_read.html"
    context_object_name = "checkin"

    def post(self, request, *args, **kwargs):
        checkins.mark_read(Actor.for_user(request.user), self.get_object())
        if request.htmx:
            return HttpResponse("")
        return redirect(safe_next(request, reverse("home")))


class CheckInDelete(OwnedObjectMixin, DetailView):
    """GET confirms; POST deletes the check-in or summary."""

    model = CheckIn
    template_name = "insights/checkin_confirm_delete.html"
    context_object_name = "checkin"

    def post(self, request, *args, **kwargs):
        checkin = self.get_object()
        checkins.delete(Actor.for_user(request.user), checkin)
        messages.success(request, f"Deleted the {checkin.noun}.")
        return redirect("insights")


class Trends(TemplateView):
    """`?month=YYYY-MM` (this month by default): the month-end projection, the month against
    last month, recent weeks, savings rate, top merchants, spending and income over the 12
    months ending with it, and a spending calendar with no-spend and dining-out days. The
    charts fetch the same numbers from the API views below."""

    template_name = "insights/trends.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        context["has_transactions"] = Transaction.objects.for_user(user).exists()
        if not context["has_transactions"]:
            return context
        today = timezone.localdate()
        this_month = charts.month_containing(today)
        span = parse_month(self.request.GET.get("month")) or this_month
        url = reverse("trends")
        include = oneoffs.wants_included(self.request.GET)
        projection = trends.projection(user, span, today, include)
        over_time = charts.spending_over_time(user, span)
        income = charts.income_vs_expenses(user, span)
        context.update(
            span=span,
            is_this_month=span == this_month,
            previous_url=f"{url}?month={span.previous().start:%Y-%m}",
            next_url=f"{url}?month={span.next().start:%Y-%m}",
            this_month_url=url,
            api_query=f"?month={span.start:%Y-%m}",
            # The projection chart counts one-offs as the page does.
            projection_query=f"?month={span.start:%Y-%m}"
            + (f"&one_offs={oneoffs.INCLUDE}" if include else ""),
            one_offs_url=oneoffs.switch_url(self.request),
            changes=trends.month_over_month(user, span),
            weeks=trends.week_over_week(user, span, today),
            savings=trends.savings_rate(user, span),
            merchants=trends.top_merchants(user, span),
            heatmap=trends.heatmap(user, span, today),
            streaks=trends.streaks(user, span, today),
            over_time=over_time,
            over_time_rows=_rows_by_month(over_time.spans, over_time.series),
            income=income,
            income_rows=list(
                zip(income.spans, income.income, income.expenses, income.net, strict=True)
            ),
            projection=projection,
            projection_rows=[
                (day, actual, projected)
                for day, actual, projected in zip(
                    projection.days, projection.actual, projection.projected, strict=True
                )
                if actual is not None or projected is not None
            ],
        )
        weeks = context["weeks"]
        context["week_rows"] = list(zip(weeks.spans, weeks.amounts, strict=True))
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


class MonthOverMonthView(ChartView):
    serializer_class = MonthOverMonthSerializer

    def compute(self, user, span):
        return trends.month_over_month(user, span)


class WeekOverWeekView(ChartView):
    serializer_class = WeekOverWeekSerializer

    def compute(self, user, span):
        return trends.week_over_week(user, span, timezone.localdate())


class SavingsRateView(ChartView):
    serializer_class = SavingsRateSerializer

    def compute(self, user, span):
        return trends.savings_rate(user, span)


class TopMerchantsView(ChartView):
    serializer_class = TopMerchantsSerializer

    def compute(self, user, span):
        return trends.top_merchants(user, span)


class ProjectionView(ChartView):
    serializer_class = ProjectionSerializer

    def compute(self, user, span):
        include = oneoffs.wants_included(self.request.query_params)
        return trends.projection(user, span, timezone.localdate(), include)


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
