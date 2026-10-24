from django.urls import path

from . import views

urlpatterns = [
    path("", views.ImportList.as_view(), name="import_list"),
    path("new/", views.ImportUpload.as_view(), name="import_upload"),
    path("new/file/", views.ImportUploadFile.as_view(), name="import_upload_file"),
    path("review/<uuid:pk>/", views.ImportGroupReview.as_view(), name="import_group"),
    path("<uuid:pk>/", views.ImportDetail.as_view(), name="import_detail"),
    path("<uuid:pk>/discard/", views.ImportDiscard.as_view(), name="import_discard"),
    path("<uuid:pk>/undo/", views.ImportUndo.as_view(), name="import_undo"),
]
