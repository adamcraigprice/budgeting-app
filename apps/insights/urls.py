from django.urls import path

from . import views

urlpatterns = [
    path("api/categories/", views.CategoryBreakdownView.as_view(), name="chart_category_breakdown"),
    path("api/over-time/", views.SpendingOverTimeView.as_view(), name="chart_spending_over_time"),
    path("api/income-expenses/", views.IncomeExpensesView.as_view(), name="chart_income_expenses"),
]
