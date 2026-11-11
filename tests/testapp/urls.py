from django.urls import path

from . import views

urlpatterns = [
    path("notes/<uuid:pk>/", views.NoteDetail.as_view(), name="note_detail"),
    path("notes/<uuid:pk>/edit/", views.NoteUpdate.as_view(), name="note_update"),
    path("notes/<uuid:pk>/delete/", views.NoteDelete.as_view(), name="note_delete"),
]

# The project's 404 page links to routes this urlconf doesn't have.
handler404 = "tests.testapp.views.not_found"
