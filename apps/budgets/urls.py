from django.urls import path

from . import views

urlpatterns = [
    path("", views.BudgetOverview.as_view(), name="budget_list"),
    path("new/", views.BudgetCreate.as_view(), name="budget_create"),
    path("<uuid:pk>/edit/", views.BudgetUpdate.as_view(), name="budget_update"),
    path("<uuid:pk>/delete/", views.BudgetDelete.as_view(), name="budget_delete"),
]
