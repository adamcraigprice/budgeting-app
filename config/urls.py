from django.contrib import admin
from django.urls import include, path, re_path

from apps.core import views as core_views
from apps.insights import views as insight_views
from apps.users import confirm as user_confirm
from apps.users import login as user_login
from apps.users import views as user_views

urlpatterns = [
    path("", insight_views.Dashboard.as_view(), name="home"),
    path("net-worth/", insight_views.NetWorth.as_view(), name="net_worth"),
    path("trends/", insight_views.Trends.as_view(), name="trends"),
    path("cron/daily/", core_views.cron_daily, name="cron_daily"),
    path("manifest.webmanifest", core_views.manifest, name="manifest"),
    path("theme/", core_views.set_theme, name="set_theme"),
    path("invite/<str:code>/", user_views.accept_invite, name="accept_invite"),
    path("signup/pending/", user_views.SignupPending.as_view(), name="signup_pending"),
    path("signup/review/<str:token>/", user_views.SignupReview.as_view(), name="signup_review"),
    path("privacy/", user_views.PrivacyNote.as_view(), name="privacy"),
    path("settings/", user_views.SettingsPage.as_view(), name="settings"),
    path("settings/checklist/", user_views.ChecklistToggle.as_view(), name="checklist_toggle"),
    path("settings/fhsa/", user_views.FhsaSettings.as_view(), name="fhsa_settings"),
    path("settings/data/", user_views.DataPage.as_view(), name="your_data"),
    path("settings/data/export/", user_views.DataExport.as_view(), name="data_export"),
    path("settings/data/delete/", user_views.AccountDelete.as_view(), name="account_delete"),
    path("settings/changes/", core_views.AuditLog.as_view(), name="audit_log"),
    path("settings/term-mode/", user_views.TermModeToggle.as_view(), name="term_mode_toggle"),
    # Before allauth's own: the sign-in page with the repeat-press guard (apps/users/login.py).
    path("accounts/login/", user_login.login, name="account_login"),
    # Also before allauth's: "check your email" with a resend, and links that explain themselves.
    path(
        "accounts/confirm-email/",
        user_confirm.ConfirmationSent.as_view(),
        name="account_email_verification_sent",
    ),
    re_path(
        r"^accounts/confirm-email/(?P<key>[-:\w]+)/$",
        user_confirm.ConfirmEmail.as_view(),
        name="account_confirm_email",
    ),
    path("accounts/", include("allauth.urls")),
    path("banking/", include("apps.banking.urls")),
    path("", include("apps.transactions.urls")),
    path("imports/", include("apps.imports.urls")),
    path("budgets/", include("apps.budgets.urls")),
    path("planning/goals/", include("apps.budgets.goal_urls")),
    path("planning/", include("apps.planning.urls")),
    path("insights/", include("apps.insights.urls")),
    path("plaid/", include("apps.plaid_sync.urls")),
    path("ai/", include("apps.ai.urls")),
    path("admin/", admin.site.urls),
]

# 400, 403, 404 and the CSRF failure page are Django's own views with our templates
# (templates/400.html and so on); 429.html is rendered by allauth and core/ratelimit.py.
handler500 = "apps.core.views.server_error"
