from django.urls import path

from . import views

urlpatterns = [
    path("", views.AISettingsPage.as_view(), name="ai_settings"),
    path("toggle/", views.AIToggle.as_view(), name="ai_toggle"),
    path("use/", views.AIUse.as_view(), name="ai_use"),
    path("models/", views.AIModels.as_view(), name="ai_models"),
    path("activity/", views.AIActivity.as_view(), name="ai_activity"),
    path("chat/", views.ChatPage.as_view(), name="ai_chat"),
    path("chat/setup/", views.SetupPage.as_view(), name="ai_setup"),
    path("chat/setup/start/", views.SetupStart.as_view(), name="ai_setup_start"),
    path("chat/setup/topic/", views.SetupMove.as_view(), name="ai_setup_move"),
    path("chat/<uuid:pk>/", views.ChatConversation.as_view(), name="ai_chat_conversation"),
    path("chat/<uuid:pk>/delete/", views.ChatDelete.as_view(), name="ai_chat_delete"),
    path("chat/turns/<uuid:pk>/", views.ChatTurn.as_view(), name="ai_chat_turn"),
    path("chat/wait/<uuid:turn>/", views.chat_wait, name="ai_chat_wait"),
    path("panel/", views.ChatDock.as_view(), name="ai_panel"),
    path("panel/new/", views.ChatDockNew.as_view(), name="ai_panel_new"),
    path("panel/turns/<uuid:pk>/", views.ChatDockTurn.as_view(), name="ai_panel_turn"),
    path(
        "panel/proposals/<uuid:pk>/",
        views.ChatDockProposal.as_view(),
        name="ai_panel_proposal",
    ),
    path(
        "panel/bundles/<uuid:pk>/",
        views.ChatDockBundle.as_view(),
        name="ai_panel_bundle",
    ),
    path("activity/limit/", views.AITokenCap.as_view(), name="ai_token_cap"),
    path("keys/new/", views.KeyConnect.as_view(), name="ai_key_connect"),
    path("keys/new/<str:provider>/", views.KeyConnect.as_view(), name="ai_key_create"),
    path("keys/<uuid:pk>/replace/", views.KeyReplace.as_view(), name="ai_key_replace"),
    path("keys/<uuid:pk>/delete/", views.KeyDelete.as_view(), name="ai_key_delete"),
    path("suggestions/", views.SuggestionList.as_view(), name="ai_suggestions"),
    path("suggestions/run/", views.suggestion_run, name="ai_suggestion_run"),
    path(
        "suggestions/accept-all/",
        views.SuggestionAcceptAll.as_view(),
        name="ai_suggestion_accept_all",
    ),
    path(
        "suggestions/<uuid:pk>/accept/",
        views.SuggestionAccept.as_view(),
        name="ai_suggestion_accept",
    ),
    path(
        "suggestions/<uuid:pk>/dismiss/",
        views.SuggestionDismiss.as_view(),
        name="ai_suggestion_dismiss",
    ),
    path("proposals/", views.ProposalList.as_view(), name="ai_proposals"),
    path("proposals/<uuid:pk>/", views.ProposalDetail.as_view(), name="ai_proposal"),
    path(
        "proposals/bundles/<uuid:pk>/",
        views.ProposalBundleDetail.as_view(),
        name="ai_proposal_bundle",
    ),
    path("proposals/<uuid:pk>/tweak/", views.ProposalTweak.as_view(), name="ai_proposal_tweak"),
    path("names/<uuid:pk>/delete/", views.AliasDelete.as_view(), name="ai_alias_delete"),
]
