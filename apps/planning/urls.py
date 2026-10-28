from django.urls import path

from . import views

urlpatterns = [
    path("", views.MonthlyPlan.as_view(), name="plan"),
    path("runway/", views.Runway.as_view(), name="runway"),
    path("scenarios/", views.Scenarios.as_view(), name="scenarios"),
    path("recurring/", views.Recurring.as_view(), name="recurring"),
    path("recurring/confirm/", views.RecurringConfirm.as_view(), name="recurring_confirm"),
    path("recurring/dismiss/", views.RecurringDismiss.as_view(), name="recurring_dismiss"),
    path(
        "recurring/dismissed/<uuid:pk>/restore/",
        views.RecurringRestore.as_view(),
        name="recurring_restore",
    ),
    path("contributions/", views.ContributionRoomPage.as_view(), name="contribution_room"),
    path("contributions/new/", views.RoomCreate.as_view(), name="room_create"),
    path("contributions/<uuid:pk>/edit/", views.RoomUpdate.as_view(), name="room_update"),
    path("contributions/<uuid:pk>/delete/", views.RoomDelete.as_view(), name="room_delete"),
    path("net-pay/", views.NetPayEstimate.as_view(), name="net_pay"),
    path("tuition/new/", views.TuitionCreate.as_view(), name="tuition_create"),
    path("tuition/<uuid:pk>/edit/", views.TuitionUpdate.as_view(), name="tuition_update"),
    path("tuition/<uuid:pk>/delete/", views.TuitionDelete.as_view(), name="tuition_delete"),
    path("items/", views.PlanItems.as_view(), name="plan_items"),
    path("terms/", views.Terms.as_view(), name="terms"),
    path("terms/new/<str:kind>/", views.TermCreate.as_view(), name="term_create"),
    path("terms/<uuid:pk>/", views.TermDetail.as_view(), name="term_detail"),
    path("terms/<uuid:pk>/edit/", views.TermUpdate.as_view(), name="term_update"),
    path("terms/<uuid:pk>/delete/", views.TermDelete.as_view(), name="term_delete"),
    path("income/new/", views.IncomeCreate.as_view(), name="income_create"),
    path("income/<uuid:pk>/edit/", views.IncomeUpdate.as_view(), name="income_update"),
    path("income/<uuid:pk>/delete/", views.IncomeDelete.as_view(), name="income_delete"),
    path("expenses/new/", views.ExpenseCreate.as_view(), name="expense_create"),
    path("expenses/<uuid:pk>/edit/", views.ExpenseUpdate.as_view(), name="expense_update"),
    path("expenses/<uuid:pk>/delete/", views.ExpenseDelete.as_view(), name="expense_delete"),
]
