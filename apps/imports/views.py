from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.template.defaultfilters import pluralize
from django.template.loader import render_to_string
from django.urls import reverse_lazy
from django.views.generic import DeleteView, DetailView, FormView, ListView
from django.views.generic.detail import SingleObjectMixin

from apps.ai import suggestions
from apps.core import ratelimit
from apps.core.audit import Actor
from apps.core.views import OwnedObjectMixin

from . import parsers, services
from .forms import MappingForm, ReviewForm, UploadForm
from .models import (
    BatchKind,
    BatchStatus,
    ColumnMapping,
    ImportBatch,
    ImportGroup,
    ImportRow,
    PendingInvestmentRow,
)

TOO_MANY_UPLOADS = "That's a lot of files at once. Wait a minute, then upload the rest."


class ImportList(ListView):
    template_name = "imports/import_list.html"

    def get_queryset(self):
        return ImportBatch.objects.for_user(self.request.user).select_related("account")


class ImportUpload(FormView):
    """Uploads one file into a new review, or into an earlier one (`?group=`). With JavaScript,
    the page picks several files and sends each to ImportUploadFile instead."""

    form_class = UploadForm
    template_name = "imports/import_upload.html"

    def post(self, request, *args, **kwargs):
        # Every posted file counts, before it's read (ACCOUNT_RATE_LIMITS["import_upload"]).
        if not ratelimit.allow(request, "import_upload"):
            return self.too_many()
        return super().post(request, *args, **kwargs)

    def too_many(self):
        return ratelimit.too_many(self.request)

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

    def form_valid(self, form):
        """Reads the file with a known layout, or with the mapping posted beside it. A file no
        layout recognises answers with the mapping form; the file isn't kept, so it's sent again
        with the mapping."""
        data = form.cleaned_data["file"].read()
        mapping_form = None
        if self.request.POST.get("mapping") == "1":
            try:
                preview = parsers.preview_of(data)
            except ValidationError as error:
                form.add_error("file", error)
                return self.form_invalid(form)
            mapping_form = self.mapping_form(preview, self.request.POST)
            if not mapping_form.is_valid():
                return self.needs_mapping(form, mapping_form)
        try:
            batch = services.create_batch(
                Actor.for_user(self.request.user),
                form.cleaned_data["account"],
                data,
                group=form.cleaned_data["group"],
                mapping=mapping_form.mapping_values() if mapping_form else None,
            )
        except parsers.UnknownLayout as unknown:
            return self.needs_mapping(form, self.mapping_form(unknown.preview))
        except ValidationError as error:
            if mapping_form is None:
                form.add_error("file", error)
                return self.form_invalid(form)
            mapping_form.add_error(None, error)
            return self.needs_mapping(form, mapping_form)
        return self.uploaded(batch)

    def mapping_form(self, preview, data=None):
        return MappingForm.for_preview(preview, data)

    def uploaded(self, batch):
        return redirect(batch.group)

    def needs_mapping(self, form, mapping_form):
        return self.render_to_response(self.get_context_data(form=form, mapping_form=mapping_form))


class ImportUploadFile(ImportUpload):
    """One file of a multi-file upload, answered in JSON for the upload page's script. A file
    that needs mapping answers with the mapping form's HTML, for the script to show and send
    back with the file."""

    http_method_names = ["post"]

    def too_many(self):
        return JsonResponse({"errors": [TOO_MANY_UPLOADS]}, status=429)

    def mapping_form(self, preview, data=None):
        # Each file's form gets its own element IDs, since several can be on the page at once.
        panel = self.request.POST.get("panel", "")
        auto_id = f"id_map{panel}_%s" if panel.isdigit() else "id_%s"
        return MappingForm.for_preview(preview, data, auto_id=auto_id)

    def uploaded(self, batch):
        return JsonResponse(
            {
                "group": str(batch.group_id),
                "review_url": batch.group.get_absolute_url(),
                "rows": batch.row_count,
                "layout": batch.get_parser_display(),
            }
        )

    def needs_mapping(self, form, mapping_form):
        message = (
            "Check the columns below, then upload again."
            if mapping_form.is_bound
            else "We don't recognise this layout yet. Say which column is which below, then "
            "upload again."
        )
        html = render_to_string(
            "imports/partials/mapping_fields.html",
            {"mapping_form": mapping_form},
            request=self.request,
        )
        return JsonResponse({"errors": [message], "mapping_html": html}, status=400)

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
            .select_related(
                "category",
                "ai_category",
                "batch__account",
                "batch__mapping",
                "duplicate_of",
                "transfer_match__account",
                "transfer_match_row__batch__account",
            )
            .order_by("batch__created_at", "position")
        )
        activity_rows = list(
            PendingInvestmentRow.objects.filter(batch__in=self.object.pending_batches())
            .select_related("batch__account")
            .order_by("batch__created_at", "position")
        )
        earlier = {}
        for row in [*rows, *activity_rows]:
            if row.batch_id not in earlier:
                earlier[row.batch_id] = list(row.batch.earlier_imports_of_same_file())
            row.batch.earlier_imports = earlier[row.batch_id]
        return ReviewForm(data, user=self.object.user, rows=rows, activity_rows=activity_rows)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["batches"] = self.object.batches.select_related("account").order_by("created_at")
        if "form" not in context and self.object.pending_batches().exists():
            context["form"] = self.review_form()
        if "form" in context:
            context["has_activity"] = bool(context["form"].activity_rows)
        context["ai_on"] = suggestions.is_ready(self.object.user)
        if context["ai_on"] and "form" in context:
            context["ai_queued"] = suggestions.queued_import_rows(
                self.object.user, self.object
            ).count()
        return context

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        form = self.review_form(request.POST)
        if not form.rows and not form.activity_rows:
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
                renames=form.renames(),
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
        return super().get_queryset().select_related("account", "group", "mapping")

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
            if batch.kind == BatchKind.INVESTMENT_ACTIVITY:
                context["investment_transactions"] = batch.investment_transactions.select_related(
                    "security"
                ).order_by("date", "created_at")
            else:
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


class ColumnMappingList(ListView):
    template_name = "imports/mapping_list.html"

    def get_queryset(self):
        return ColumnMapping.objects.for_user(self.request.user)


class ColumnMappingUpdate(OwnedObjectMixin, SingleObjectMixin, FormView):
    """Changes which column is which (and, for a file with no header row, the column names)."""

    model = ColumnMapping
    form_class = MappingForm
    template_name = "imports/mapping_form.html"

    def dispatch(self, request, *args, **kwargs):
        self.object = self.get_object()
        return super().dispatch(request, *args, **kwargs)

    def get_form(self, form_class=None):
        return MappingForm.for_mapping(self.object, **self.get_form_kwargs())

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs.pop("initial")
        kwargs.pop("prefix")
        return kwargs

    def form_valid(self, form):
        try:
            services.update_mapping(
                Actor.for_user(self.request.user), self.object, **form.mapping_values()
            )
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(self.request, "Column mapping saved. It applies to your next imports.")
        return redirect("column_mapping_list")


class ColumnMappingDelete(OwnedObjectMixin, DeleteView):
    model = ColumnMapping
    template_name = "imports/mapping_confirm_delete.html"
    success_url = reverse_lazy("column_mapping_list")

    def form_valid(self, form):
        services.delete_mapping(Actor.for_user(self.request.user), self.object)
        messages.success(self.request, "Column mapping deleted.")
        return redirect(self.success_url)
