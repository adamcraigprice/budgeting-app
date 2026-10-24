from django.contrib import admin
from django.urls import include, path

from apps.core import views as core_views
from apps.users import views as user_views

urlpatterns = [
    path("", core_views.home, name="home"),
    path("invite/<str:code>/", user_views.accept_invite, name="accept_invite"),
    path("accounts/", include("allauth.urls")),
    path("banking/", include("apps.banking.urls")),
    path("", include("apps.transactions.urls")),
    path("imports/", include("apps.imports.urls")),
    path("admin/", admin.site.urls),
]
