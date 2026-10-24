from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.template.defaultfilters import pluralize
from django.views.generic import DetailView, FormView, ListView

from apps.core.audit import Actor
from apps.core.views import OwnedObjectMixin

from . import parsers, services
from .forms import ReviewForm, UploadForm
from .models import BatchStatus, ImportBatch, ImportGroup, ImportRow


class ImportList(ListView):
    template_name = "imports/import_list.html"

    def get_queryset(self):
        return ImportBatch.objects.for_user(self.request.user).select_related("account")


class ImportUpload(FormView):
    """Uploads one file into a new review, or into an earlier one (`?group=`). With JavaScript,
    the page picks several files and sends each to ImportUploadFile instead."""

    form_class = UploadForm
    template_name = "imports/import_upload.html"

    def get_group(self):
        pk = self.request.GET.get("group")
        if not pk:
            return None
        return get_object_or_404(ImportGroup.objects.for_user(self.request.user), pk=pk)

    def get_initial(self):
        group = self.get_group()
        return {"group": group.pk} if group else {}

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "user": self.request.user}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["supported"] = parsers.SUPPORTED
        context["accounts"] = [
            {"id": str(account.pk), "name": str(account)}
            for account in context["form"].fields["account"].queryset
        ]
        return context

    def create_batch(self, form):
        return services.create_batch(
            Actor.for_user(self.request.user),
            form.cleaned_data["account"],
            form.cleaned_data["file"].read(),
            group=form.cleaned_data["group"],
        )

    def form_valid(self, form):
        try:
            batch = self.create_batch(form)
        except ValidationError as error:
            form.add_error("file", error)
            return self.form_invalid(form)
        return redirect(batch.group)


class ImportUploadFile(ImportUpload):
    """One file of a multi-file upload, answered in JSON for the upload page's script."""

    http_method_names = ["post"]

    def form_valid(self, form):
        try:
            batch = self.create_batch(form)
        except ValidationError as error:
            form.add_error("file", error)
            return self.form_invalid(form)
        return JsonResponse(
            {
                "group": str(batch.group_id),
                "review_url": batch.group.get_absolute_url(),
                "rows": batch.row_count,
                "layout": batch.get_parser_display(),
            }
        )

    def form_invalid(self, form):
        errors = [message for messages in form.errors.values() for message in messages]
        return JsonResponse({"errors": errors}, status=400)


class ImportGroupReview(OwnedObjectMixin, DetailView):
    """Reviews every file of an upload still waiting, on one page (POST confirms them all)."""

    model = ImportGroup
    context_object_name = "group"
    template_name = "imports/import_group.html"

    def review_form(self, data=None):
        rows = list(
            ImportRow.objects.filter(batch__in=self.object.pending_batches())
            .select_related("category", "batch__account")
            .order_by("batch__created_at", "position")
        )
        earlier = {}
        for row in rows:
            if row.batch_id not in earlier:
                earlier[row.batch_id] = list(row.batch.earlier_imports_of_same_file())
            row.batch.earlier_imports = earlier[row.batch_id]
        return ReviewForm(data, user=self.object.user, rows=rows)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["batches"] = self.object.batches.select_related("account").order_by("created_at")
        if "form" not in context and self.object.pending_batches().exists():
            context["form"] = self.review_form()
        return context

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        form = self.review_form(request.POST)
        if not form.rows:
            messages.error(request, "Nothing in this import is waiting for review.")
            return redirect(self.object)
        if not form.is_valid():
            return self.render_to_response(self.get_context_data(form=form))
        try:
            batches = services.confirm_group(
                Actor.for_user(request.user),
                self.object,
                excluded=form.excluded(),
                categories=form.chosen_categories(),
            )
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
            return redirect(self.object)
        count = sum(batch.committed_count for batch in batches)
        messages.success(request, f"Imported {count} transaction{pluralize(count)}.")
        return redirect(self.object)


class ImportDetail(OwnedObjectMixin, DetailView):
    """Shows what an import created. A batch still waiting is reviewed with its group."""

    model = ImportBatch
    context_object_name = "batch"
    template_name = "imports/import_detail.html"

    def get_queryset(self):
        return super().get_queryset().select_related("account", "group")

    def get(self, request, *args, **kwargs):
        self.object = self.get_object()
        if self.object.status == BatchStatus.PARSED:
            return redirect(self.object.group)
        return self.render_to_response(self.get_context_data(object=self.object))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        batch = self.object
        context["earlier_imports"] = batch.earlier_imports_of_same_file()
        if batch.status == BatchStatus.COMMITTED:
            context["transactions"] = batch.transactions.select_related("category")
        return context


class BatchActionView(OwnedObjectMixin, DetailView):
    """GET confirms, POST runs `action` on the batch."""

    model = ImportBatch
    context_object_name = "batch"

    def action(self, actor, batch):
        raise NotImplementedError

    def done_url(self, batch):
        return batch

    def post(self, request, *args, **kwargs):
        batch = self.get_object()
        try:
            batch = self.action(Actor.for_user(request.user), batch)
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
            return redirect(batch)
        messages.success(request, self.done_message)
        return redirect(self.done_url(batch))


class ImportDiscard(BatchActionView):
    template_name = "imports/import_confirm_discard.html"
    done_message = "Discarded the file. Nothing from it was added."

    def action(self, actor, batch):
        return services.discard_batch(actor, batch)

    def done_url(self, batch):
        # Back to the review while other files in it still wait.
        return batch.group if batch.group.pending_batches().exists() else batch


class ImportUndo(BatchActionView):
    template_name = "imports/import_confirm_undo.html"
    done_message = "Undid the import and removed its transactions."

    def action(self, actor, batch):
        return services.undo_batch(actor, batch)
