from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import redirect
from django.template.defaultfilters import pluralize
from django.views.generic import DetailView, FormView, ListView

from apps.core.audit import Actor
from apps.core.views import OwnedObjectMixin

from . import services
from .forms import ReviewForm, UploadForm
from .models import BatchStatus, ImportBatch


class ImportList(ListView):
    template_name = "imports/import_list.html"

    def get_queryset(self):
        return ImportBatch.objects.for_user(self.request.user).select_related("account")


class ImportUpload(FormView):
    form_class = UploadForm
    template_name = "imports/import_upload.html"

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "user": self.request.user}

    def form_valid(self, form):
        try:
            batch = services.create_batch(
                Actor.for_user(self.request.user),
                form.cleaned_data["account"],
                form.cleaned_data["file"].read(),
            )
        except ValidationError as error:
            form.add_error("file", error)
            return self.form_invalid(form)
        return redirect(batch)


class ImportDetail(OwnedObjectMixin, DetailView):
    """Reviews a pending batch (POST confirms it), or shows what an import created."""

    model = ImportBatch
    context_object_name = "batch"
    template_name = "imports/import_detail.html"

    def get_queryset(self):
        return super().get_queryset().select_related("account")

    def review_form(self, data=None):
        rows = list(self.object.rows.select_related("category"))
        return ReviewForm(data, batch=self.object, rows=rows)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        batch = self.object
        context["earlier_imports"] = batch.earlier_imports_of_same_file()
        if batch.status == BatchStatus.PARSED:
            context.setdefault("form", self.review_form())
        elif batch.status == BatchStatus.COMMITTED:
            context["transactions"] = batch.transactions.select_related("category")
        return context

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        if self.object.status != BatchStatus.PARSED:
            messages.error(request, "This batch isn't waiting for review.")
            return redirect(self.object)
        form = self.review_form(request.POST)
        if not form.is_valid():
            return self.render_to_response(self.get_context_data(form=form))
        try:
            batch = services.confirm_batch(
                Actor.for_user(request.user),
                self.object,
                excluded=form.excluded(),
                categories=form.chosen_categories(),
            )
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
            return redirect(self.object)
        count = batch.committed_count
        messages.success(request, f"Imported {count} transaction{pluralize(count)}.")
        return redirect(batch)


class BatchActionView(OwnedObjectMixin, DetailView):
    """GET confirms, POST runs `action` on the batch."""

    model = ImportBatch
    context_object_name = "batch"

    def action(self, actor, batch):
        raise NotImplementedError

    def post(self, request, *args, **kwargs):
        batch = self.get_object()
        try:
            batch = self.action(Actor.for_user(request.user), batch)
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
            return redirect(batch)
        messages.success(request, self.done_message)
        return redirect(batch)


class ImportDiscard(BatchActionView):
    template_name = "imports/import_confirm_discard.html"
    done_message = "Discarded the import. Nothing was added."

    def action(self, actor, batch):
        return services.discard_batch(actor, batch)


class ImportUndo(BatchActionView):
    template_name = "imports/import_confirm_undo.html"
    done_message = "Undid the import and removed its transactions."

    def action(self, actor, batch):
        return services.undo_batch(actor, batch)
