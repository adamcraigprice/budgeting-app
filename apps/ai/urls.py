from django.urls import path

from . import views

urlpatterns = [
    path("", views.AISettingsPage.as_view(), name="ai_settings"),
    path("toggle/", views.AIToggle.as_view(), name="ai_toggle"),
    path("models/", views.AIModels.as_view(), name="ai_models"),
    path("keys/new/<str:provider>/", views.KeyCreate.as_view(), name="ai_key_create"),
    path("keys/<uuid:pk>/replace/", views.KeyReplace.as_view(), name="ai_key_replace"),
    path("keys/<uuid:pk>/delete/", views.KeyDelete.as_view(), name="ai_key_delete"),
]
