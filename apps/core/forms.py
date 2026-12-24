import hashlib

from django import forms
from django.forms.boundfield import BoundField
from django.utils.choices import flatten_choices

from . import audit_log
from .models import AuditEvent, OwnedModel

# The hidden field of an edit form: a hash of each value the page was opened with.
OPENED = "opened_with"


class OwnedModelForm(forms.ModelForm):
    """A ModelForm for the signed-in user: every choice of an OwnedModel (an account, a category)
    is limited to that user's own rows, so a posted ID of someone else's row fails validation.
    Views pass `user=` (OwnedObjectMixin does) and hand `model_data()` to a service.

    An edit form can be saved from a page opened before the last change (a second tab, a phone).
    What the person left alone on that page keeps today's value; a field changed in both places
    is an error that names today's value, and saving again uses theirs."""

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        for field in self.fields.values():
            queryset = getattr(field, "queryset", None)
            if queryset is not None and issubclass(queryset.model, OwnedModel):
                field.queryset = (
                    queryset.filter(user=user) if user.is_authenticated else queryset.none()
                )

    def get_context(self):
        # Beside the form's own fields rather than one of them: it's never a value to save.
        context = super().get_context()
        if not self.instance._state.adding:
            field = forms.CharField(widget=forms.HiddenInput, initial=self._opened_with)
            context["hidden_fields"].append(BoundField(self, field, OPENED))
        return context

    def _values_now(self):
        """Every field with its current value, both as a browser posts them back."""
        for name, field in self.fields.items():
            if not field.disabled:
                yield name, field, _as_posted(field, self.get_initial_for_field(field, name))

    def _opened_with(self):
        return " ".join(f"{name}:{_hash(value)}" for name, _, value in self._values_now())

    def full_clean(self):
        clashes = self._catch_up() if self.add_prefix(OPENED) in self.data else {}
        super().full_clean()
        for name, message in clashes.items():
            self.add_error(name, message)

    def _catch_up(self):
        """Brings a post from an older page up to date, and returns {field: message} for what
        changed both there and here."""
        stamp = self.data[self.add_prefix(OPENED)]
        opened = dict(part.split(":", 1) for part in stamp.split() if ":" in part)
        data, clashes = self.data.copy(), {}
        for name, field, now in self._values_now():
            if name not in opened or opened[name] == _hash(now):
                continue
            key = self.add_prefix(name)
            posted = _as_posted(field, field.widget.value_from_datadict(data, self.files, key))
            if opened[name] == _hash(posted):  # left alone on that page
                if isinstance(field.widget, forms.CheckboxInput) and not now:
                    data.pop(key, None)
                else:
                    data[key] = now.replace("\n", "\r\n")
            elif posted != now:
                clashes[name] = _changed_meanwhile(field, now)
        data[self.add_prefix(OPENED)] = self._opened_with()
        self.data = data
        return clashes

    def model_data(self):
        """Cleaned values for the model fields this form edits, as keyword arguments."""
        model_fields = {field.name for field in self._meta.model._meta.concrete_fields}
        return {name: value for name, value in self.cleaned_data.items() if name in model_fields}


def _as_posted(field, value):
    """A field's value as text, the same for one from the database and one from a browser."""
    if isinstance(field.widget, forms.CheckboxInput):
        return "on" if value else ""
    value = field.widget.format_value(field.prepare_value(value))
    if isinstance(value, list | tuple):  # what a select or radio group makes of one value
        value = " ".join(value)
    return "\n".join(str("" if value is None else value).split("\r\n")).strip()


def _hash(value):
    return hashlib.sha256(value.encode()).hexdigest()[:16]


def _changed_meanwhile(field, now):
    if isinstance(field.widget, forms.CheckboxInput):
        now = "on" if now else "off"
    elif isinstance(field.widget, forms.Textarea):
        now = ""  # too long to quote
    elif hasattr(field, "choices"):
        labels = {str(value): str(label) for value, label in flatten_choices(field.choices)}
        now = labels.get(now, "")
    elif isinstance(field, forms.DateField) and now:
        day = field.to_python(now)
        now = f"{day.day} {day:%b %Y}"
    changed = f"changed to {now}" if now else "changed"
    return f"This was {changed} while this page was open. Save again to use yours."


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
