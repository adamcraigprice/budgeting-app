from django.shortcuts import render

from .forms import OwnedModelForm


def home(request):
    return render(request, "core/home.html")


class OwnedObjectMixin:
    """For class-based views over an OwnedModel: the queryset is the signed-in user's rows only,
    so another user's object is a 404, and OwnedModelForms get `user=`. Put it before the Django
    view class. Writes still go through services (form_valid calls them, not form.save())."""

    def get_queryset(self):
        queryset, user = super().get_queryset(), self.request.user
        return queryset.filter(user=user) if user.is_authenticated else queryset.none()

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        if issubclass(self.get_form_class(), OwnedModelForm):
            kwargs["user"] = self.request.user
        return kwargs
