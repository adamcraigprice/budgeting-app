from apps.core.forms import OwnedModelForm

from .models import Note


class NoteForm(OwnedModelForm):
    class Meta:
        model = Note
        fields = ["title", "amount", "folder", "body"]
