from django.urls import path

from . import views

urlpatterns = [
    path("api/categories/", views.CategoryBreakdownView.as_view(), name="chart_category_breakdown"),
    path("api/over-time/", views.SpendingOverTimeView.as_view(), name="chart_spending_over_time"),
    path("api/income-expenses/", views.IncomeExpensesView.as_view(), name="chart_income_expenses"),
    path(
        "api/month-over-month/", views.MonthOverMonthView.as_view(), name="chart_month_over_month"
    ),
    path("api/week-over-week/", views.WeekOverWeekView.as_view(), name="chart_week_over_week"),
    path("api/savings-rate/", views.SavingsRateView.as_view(), name="chart_savings_rate"),
    path("api/top-merchants/", views.TopMerchantsView.as_view(), name="chart_top_merchants"),
    path("api/projection/", views.ProjectionView.as_view(), name="chart_projection"),
    path("api/net-worth/", views.NetWorthView.as_view(), name="chart_net_worth"),
    path("api/allocation/", views.AllocationView.as_view(), name="chart_allocation"),
]
