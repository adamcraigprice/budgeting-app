from django.urls import path

from . import views

urlpatterns = [
    path("", views.Connections.as_view(), name="plaid_connections"),
    path(
        "keys/new/<str:environment>/",
        views.CredentialsCreate.as_view(),
        name="plaid_credentials_create",
    ),
    path(
        "keys/<uuid:pk>/replace/",
        views.CredentialsReplace.as_view(),
        name="plaid_credentials_replace",
    ),
    path("keys/<uuid:pk>/check/", views.CredentialsCheck.as_view(), name="plaid_credentials_check"),
    path(
        "keys/<uuid:pk>/delete/", views.CredentialsDelete.as_view(), name="plaid_credentials_delete"
    ),
]
