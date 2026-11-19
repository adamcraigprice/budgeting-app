from django.urls import path

from . import views

urlpatterns = [
    path("accounts/", views.AccountList.as_view(), name="account_list"),
    path("accounts/returns/", views.InvestmentReturns.as_view(), name="investment_returns"),
    path("accounts/new/", views.AccountCreate.as_view(), name="account_create"),
    path("accounts/<uuid:pk>/", views.AccountDetail.as_view(), name="account_detail"),
    path("accounts/<uuid:pk>/edit/", views.AccountUpdate.as_view(), name="account_update"),
    path("accounts/<uuid:pk>/archive/", views.AccountArchive.as_view(), name="account_archive"),
    path("accounts/<uuid:pk>/merge/", views.AccountMerge.as_view(), name="account_merge"),
    path("accounts/<uuid:pk>/balance/", views.BalanceCreate.as_view(), name="balance_create"),
    path("accounts/<uuid:pk>/holdings/", views.HoldingsEdit.as_view(), name="holdings_edit"),
    path("balances/<uuid:pk>/delete/", views.BalanceDelete.as_view(), name="balance_delete"),
]
