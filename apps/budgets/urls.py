from django.urls import include, path

from . import views
from .models import FundKind


def fund_patterns(prefix, kind):
    """The pages of one kind of fund (sinking funds here, goals in goal_urls.py)."""
    k = {"kind": kind}
    return [
        path("", views.FundList.as_view(**k), name=f"{prefix}_list"),
        path("new/", views.FundCreate.as_view(**k), name=f"{prefix}_create"),
        path("<uuid:pk>/", views.FundDetail.as_view(**k), name=f"{prefix}_detail"),
        path("<uuid:pk>/edit/", views.FundUpdate.as_view(**k), name=f"{prefix}_update"),
        path(
            "<uuid:pk>/add/",
            views.FundAdjust.as_view(direction="add", **k),
            name=f"{prefix}_add",
        ),
        path(
            "<uuid:pk>/take-out/",
            views.FundAdjust.as_view(direction="take_out", **k),
            name=f"{prefix}_take_out",
        ),
        path("<uuid:pk>/archive/", views.FundArchive.as_view(**k), name=f"{prefix}_archive"),
        path("<uuid:pk>/delete/", views.FundDelete.as_view(**k), name=f"{prefix}_delete"),
    ]


urlpatterns = [
    path("", views.BudgetOverview.as_view(), name="budget_list"),
    path("new/", views.BudgetCreate.as_view(), name="budget_create"),
    path("<uuid:pk>/edit/", views.BudgetUpdate.as_view(), name="budget_update"),
    path("<uuid:pk>/delete/", views.BudgetDelete.as_view(), name="budget_delete"),
    path("funds/", include(fund_patterns("fund", FundKind.FUND))),
]
