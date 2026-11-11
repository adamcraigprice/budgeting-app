"""Views written the way app views should be: scoped by the mixin, writes through services."""

from django.http import HttpResponse, HttpResponseNotFound
from django.shortcuts import redirect
from django.views.generic import DeleteView, DetailView, UpdateView

from apps.core import services
from apps.core.audit import Actor
from apps.core.views import OwnedObjectMixin

from .forms import NoteForm
from .models import Note


class NoteDetail(OwnedObjectMixin, DetailView):
    model = Note

    def render_to_response(self, context, **kwargs):
        return HttpResponse(self.object.title)


class NoteUpdate(OwnedObjectMixin, UpdateView):
    model = Note
    form_class = NoteForm

    def form_valid(self, form):
        services.update(Actor.for_user(self.request.user), self.object, **form.model_data())
        return redirect("note_detail", pk=self.object.pk)

    def render_to_response(self, context, **kwargs):
        return HttpResponse(str(context["form"].errors), status=200)


class NoteDelete(OwnedObjectMixin, DeleteView):
    model = Note

    def form_valid(self, form):
        services.delete(Actor.for_user(self.request.user), self.object)
        return HttpResponse("deleted")

    def render_to_response(self, context, **kwargs):
        return HttpResponse("confirm")


def not_found(request, exception):
    return HttpResponseNotFound()
