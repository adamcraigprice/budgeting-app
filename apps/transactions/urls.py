from django.urls import path

from . import views

urlpatterns = [
    path("categories/", views.CategoryList.as_view(), name="category_list"),
    path("categories/new/", views.CategoryCreate.as_view(), name="category_create"),
    path("categories/<uuid:pk>/edit/", views.CategoryUpdate.as_view(), name="category_update"),
    path("categories/<uuid:pk>/archive/", views.CategoryArchive.as_view(), name="category_archive"),
    path("categories/<uuid:pk>/delete/", views.CategoryDelete.as_view(), name="category_delete"),
    path("transactions/", views.TransactionList.as_view(), name="transaction_list"),
    path("transactions/new/", views.TransactionCreate.as_view(), name="transaction_create"),
    path("transactions/one-offs/", views.OneOffList.as_view(), name="one_off_list"),
    path("transactions/transfers/", views.TransferList.as_view(), name="transfer_list"),
    path("transactions/<uuid:pk>/", views.TransactionDetail.as_view(), name="transaction_detail"),
    path(
        "transactions/<uuid:pk>/edit/",
        views.TransactionUpdate.as_view(),
        name="transaction_update",
    ),
    path(
        "transactions/<uuid:pk>/delete/",
        views.TransactionDelete.as_view(),
        name="transaction_delete",
    ),
    path(
        "transactions/<uuid:pk>/category/",
        views.TransactionRecategorize.as_view(),
        name="transaction_recategorize",
    ),
    path(
        "transactions/<uuid:pk>/category/apply/",
        views.TransactionApplyCategory.as_view(),
        name="transaction_apply_category",
    ),
    path(
        "transactions/<uuid:pk>/transfer/",
        views.TransactionTransfer.as_view(),
        name="transaction_transfer",
    ),
    path(
        "transactions/<uuid:pk>/room/",
        views.TransactionRegisteredFlow.as_view(),
        name="transaction_registered_flow",
    ),
    path(
        "transactions/<uuid:pk>/one-off/",
        views.TransactionOneOff.as_view(),
        name="transaction_one_off",
    ),
    path(
        "transactions/<uuid:pk>/label/",
        views.TransactionLabel.as_view(),
        name="transaction_label",
    ),
    path("labels/", views.LabelList.as_view(), name="label_list"),
    path("labels/<uuid:pk>/edit/", views.LabelUpdate.as_view(), name="label_update"),
    path("labels/<uuid:pk>/delete/", views.LabelDelete.as_view(), name="label_delete"),
    path(
        "transactions/<uuid:pk>/transfer/unmark/",
        views.TransactionUnmarkTransfer.as_view(),
        name="transaction_unmark_transfer",
    ),
]
