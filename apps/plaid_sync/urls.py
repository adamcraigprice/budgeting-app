from django.urls import path

from . import views

urlpatterns = [
    path("", views.Connections.as_view(), name="plaid_connections"),
    path("guide/", views.SetupGuide.as_view(), name="plaid_guide"),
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
    path("keys/<uuid:pk>/link/", views.PlaidLink.as_view(), name="plaid_link"),
    path("items/<uuid:pk>/refresh/", views.ItemRefresh.as_view(), name="plaid_item_refresh"),
    path("items/<uuid:pk>/reconnect/", views.PlaidReconnect.as_view(), name="plaid_reconnect"),
    path("items/<uuid:pk>/sync/", views.ItemSync.as_view(), name="plaid_item_sync"),
    path("sync/stale/", views.sync_stale, name="plaid_sync_stale"),
    path("webhook/", views.webhook, name="plaid_webhook"),
    path(
        "items/<uuid:pk>/disconnect/", views.ItemDisconnect.as_view(), name="plaid_item_disconnect"
    ),
]
