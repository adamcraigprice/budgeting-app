from django import forms

from .models import OwnedModel


class OwnedModelForm(forms.ModelForm):
    """A ModelForm for the signed-in user: every choice of an OwnedModel (an account, a category)
    is limited to that user's own rows, so a posted ID of someone else's row fails validation.
    Views pass `user=` (OwnedObjectMixin does) and hand `model_data()` to a service."""

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        for field in self.fields.values():
            queryset = getattr(field, "queryset", None)
            if queryset is not None and issubclass(queryset.model, OwnedModel):
                field.queryset = (
                    queryset.filter(user=user) if user.is_authenticated else queryset.none()
                )

    def model_data(self):
        """Cleaned values for the model fields this form edits, as keyword arguments."""
        model_fields = {field.name for field in self._meta.model._meta.concrete_fields}
        return {name: value for name, value in self.cleaned_data.items() if name in model_fields}
