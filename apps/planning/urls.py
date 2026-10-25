from django.urls import path

from . import views

urlpatterns = [
    path("", views.MonthlyPlan.as_view(), name="plan"),
    path("items/", views.PlanItems.as_view(), name="plan_items"),
    path("income/new/", views.IncomeCreate.as_view(), name="income_create"),
    path("income/<uuid:pk>/edit/", views.IncomeUpdate.as_view(), name="income_update"),
    path("income/<uuid:pk>/delete/", views.IncomeDelete.as_view(), name="income_delete"),
    path("expenses/new/", views.ExpenseCreate.as_view(), name="expense_create"),
    path("expenses/<uuid:pk>/edit/", views.ExpenseUpdate.as_view(), name="expense_update"),
    path("expenses/<uuid:pk>/delete/", views.ExpenseDelete.as_view(), name="expense_delete"),
]
