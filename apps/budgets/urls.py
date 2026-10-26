from django.urls import path

from . import views

urlpatterns = [
    path("", views.BudgetOverview.as_view(), name="budget_list"),
    path("new/", views.BudgetCreate.as_view(), name="budget_create"),
    path("<uuid:pk>/edit/", views.BudgetUpdate.as_view(), name="budget_update"),
    path("<uuid:pk>/delete/", views.BudgetDelete.as_view(), name="budget_delete"),
    path("funds/", views.FundList.as_view(), name="fund_list"),
    path("funds/new/", views.FundCreate.as_view(), name="fund_create"),
    path("funds/<uuid:pk>/", views.FundDetail.as_view(), name="fund_detail"),
    path("funds/<uuid:pk>/edit/", views.FundUpdate.as_view(), name="fund_update"),
    path("funds/<uuid:pk>/add/", views.FundAdjust.as_view(direction="add"), name="fund_add"),
    path(
        "funds/<uuid:pk>/take-out/",
        views.FundAdjust.as_view(direction="take_out"),
        name="fund_take_out",
    ),
    path("funds/<uuid:pk>/archive/", views.FundArchive.as_view(), name="fund_archive"),
    path("funds/<uuid:pk>/delete/", views.FundDelete.as_view(), name="fund_delete"),
]
