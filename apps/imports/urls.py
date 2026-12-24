from django.urls import path

from . import views

urlpatterns = [
    path("", views.ImportList.as_view(), name="import_list"),
    path("new/", views.ImportUpload.as_view(), name="import_upload"),
    path("new/form/", views.ImportIntake.as_view(), name="import_intake"),
    path("new/check/", views.ImportCheck.as_view(), name="import_check"),
    path("new/file/", views.ImportUploadFile.as_view(), name="import_upload_file"),
    path("review/<uuid:pk>/", views.ImportGroupReview.as_view(), name="import_group"),
    path("<uuid:pk>/", views.ImportDetail.as_view(), name="import_detail"),
    path("<uuid:pk>/discard/", views.ImportDiscard.as_view(), name="import_discard"),
    path("<uuid:pk>/undo/", views.ImportUndo.as_view(), name="import_undo"),
    path("mappings/", views.ColumnMappingList.as_view(), name="column_mapping_list"),
    path("mappings/<uuid:pk>/", views.ColumnMappingUpdate.as_view(), name="column_mapping_update"),
    path(
        "mappings/<uuid:pk>/delete/",
        views.ColumnMappingDelete.as_view(),
        name="column_mapping_delete",
    ),
]
