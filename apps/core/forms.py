from django import forms

from . import audit_log
from .models import AuditEvent, OwnedModel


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


class AuditFilterForm(forms.Form):
    """The change log's filters. The kinds of change and of thing offered are the ones in the
    user's own log."""

    actor = forms.ChoiceField(label="Made by", required=False)
    action = forms.ChoiceField(label="Change", required=False)
    type = forms.ChoiceField(label="What", required=False)
    start = forms.DateField(
        label="From", required=False, widget=forms.DateInput(attrs={"type": "date"})
    )
    end = forms.DateField(
        label="To", required=False, widget=forms.DateInput(attrs={"type": "date"})
    )

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        events = AuditEvent.objects.for_user(user).order_by()
        self.fields["actor"].choices = [
            ("", "Anyone"),
            *((value, audit_log.actor_label(value)) for value in AuditEvent.ActorType.values),
        ]
        actions = events.values_list("action", flat=True).distinct()
        self.fields["action"].choices = [
            ("", "Any change"),
            *sorted(((a, audit_log.action_label(a)) for a in actions), key=lambda c: c[1]),
        ]
        types = events.values_list("object_type", flat=True).distinct()
        self.fields["type"].choices = [
            ("", "Everything"),
            *sorted(((t, audit_log.type_label(t)) for t in types), key=lambda c: c[1]),
        ]

    def filter(self, events):
        """An invalid filter (a hand-edited URL) shows everything, with the field's error."""
        if not self.is_valid():
            return events
        data = self.cleaned_data
        if data["actor"]:
            events = events.filter(actor_type=data["actor"])
        if data["action"]:
            events = events.filter(action=data["action"])
        if data["type"]:
            events = events.filter(object_type=data["type"])
        if data["start"]:
            events = events.filter(created_at__date__gte=data["start"])
        if data["end"]:
            events = events.filter(created_at__date__lte=data["end"])
        return events
