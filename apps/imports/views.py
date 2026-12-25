from dataclasses import asdict

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.defaultfilters import pluralize
from django.template.loader import render_to_string
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.generic import DeleteView, DetailView, FormView, ListView, View
from django.views.generic.detail import SingleObjectMixin

from apps.ai import suggestions
from apps.banking import services as banking
from apps.banking.models import AccountType
from apps.core import dates, ratelimit
from apps.core.audit import Actor
from apps.core.money import Currency
from apps.core.templatetags.money import signed_money
from apps.core.views import OwnedObjectMixin

from . import balances, coverage, intake, parsers, recap, services
from .forms import CheckForm, MappingForm, ReviewForm, UploadForm
from .models import (
    BatchKind,
    BatchStatus,
    ColumnMapping,
    ImportBatch,
    ImportGroup,
    ImportRow,
    PendingInvestmentRow,
)

# Finished imports shown before the older ones fold away.
RECENT_IMPORTS = 8
TOO_MANY_UPLOADS = "That's a lot of files at once. Wait a minute, then upload the rest."


def catch_up(user):
    """What partials/catch_up.html shows."""
    found = coverage.coverage(user, timezone.localdate())
    return {"coverage": found, "behind": [each for each in found if each.is_behind]}


class ImportList(ListView):
    template_name = "imports/import_list.html"

    def get_queryset(self):
        return ImportBatch.objects.for_user(self.request.user).select_related("account")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        batches = context["object_list"]
        done = [batch for batch in batches if batch.status != BatchStatus.PARSED]
        return context | {
            "waiting": [batch for batch in batches if batch.status == BatchStatus.PARSED],
            "recent": done[:RECENT_IMPORTS],
            "older": done[RECENT_IMPORTS:],
            **catch_up(self.request.user),
        }


class ImportUpload(FormView):
    """Uploads one file into a new review, or into an earlier one (`?group=`). With JavaScript,
    the page reads several files with ImportCheck, shows which account each belongs to, and
    sends each to ImportUploadFile instead."""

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
        context["account_types"] = AccountType.choices
        context["currencies"] = Currency.choices
        return context | catch_up(self.request.user)

    def account_for(self, form, data, mapping):
        """The picked account, the new one the form describes, or the one the file plainly
        belongs to; a ValidationError when it could be more than one."""
        if form.cleaned_data["account"]:
            return form.cleaned_data["account"]
        if fields := form.new_account():
            user = self.request.user
            return banking.create_account(Actor.for_user(user), user=user, **fields)
        match = intake.inspect(self.request.user, data, mapping, is_pasted(self.request)).match
        if match.account and match.sure:
            return match.account
        raise ValidationError("Pick the account this statement is for.", code="account")

    def form_valid(self, form):
        """Reads the file with a known layout, or with the mapping posted beside it. A file no
        layout recognises answers with the mapping form; the file isn't kept, so it's sent again
        with the mapping."""
        data = form.cleaned_data["file"].read()
        copied = is_pasted(self.request)
        mapping_form = None
        if self.request.POST.get("mapping") == "1":
            try:
                preview = parsers.preview_of(data, copied)
            except ValidationError as error:
                form.add_error("file", error)
                return self.form_invalid(form)
            mapping_form = self.mapping_form(preview, self.request.POST)
            if not mapping_form.is_valid():
                return self.needs_mapping(form, mapping_form)
        mapping = mapping_form.mapping_values() if mapping_form else None
        try:
            # All or nothing: a file that can't be read leaves no new account behind.
            with transaction.atomic():
                batch = services.create_batch(
                    Actor.for_user(self.request.user),
                    self.account_for(form, data, mapping),
                    data,
                    group=form.cleaned_data["group"],
                    mapping=mapping,
                    opened_account=form.new_account() is not None,
                    copied=copied,
                )
        except parsers.UnknownLayout as unknown:
            return self.needs_mapping(form, self.mapping_form(unknown.preview))
        except ValidationError as error:
            if getattr(error, "code", None) == "account":
                form.add_error("account", error)
                return self.form_invalid(form)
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


class ImportCheck(View):
    """Says what a dropped file is before anything is saved (intake.inspect), in JSON for the
    upload page's script: its layout, dates, totals and closing balance, the account it matches
    and why, and for a layout we haven't seen, how its columns read. The file is read in memory
    and dropped; the upload sends it again."""

    http_method_names = ["post"]

    def post(self, request):
        if not ratelimit.allow(request, "import_check"):
            return JsonResponse({"errors": [TOO_MANY_UPLOADS]}, status=429)
        form = CheckForm(request.POST, request.FILES)
        if not form.is_valid():
            return JsonResponse({"errors": all_errors(form)}, status=400)
        data = form.cleaned_data["file"].read()
        copied = is_pasted(request)
        mapping_form = None
        try:
            if request.POST.get("mapping") == "1":
                preview = parsers.preview_of(data, copied)
                mapping_form = panel_mapping_form(request, preview, request.POST)
                if not mapping_form.is_valid():
                    return JsonResponse({"errors": all_errors(mapping_form)}, status=400)
            found = intake.inspect(
                request.user, data, mapping_form and mapping_form.mapping_values(), copied
            )
        except ValidationError as error:
            return JsonResponse({"errors": error.messages}, status=400)
        answer = describe(found)
        if found.needs_mapping and mapping_form is None:
            answer["mapping_html"] = render_to_string(
                "imports/partials/mapping_fields.html",
                {"mapping_form": panel_mapping_form(request, found.preview, initial=found.guess)},
                request=request,
            )
        return JsonResponse(answer)


def is_pasted(request):
    """True for rows typed or pasted into the box, which the script sends as a file."""
    return request.POST.get("pasted") == "1"


def all_errors(form):
    return [message for messages in form.errors.values() for message in messages]


def panel_mapping_form(request, preview, data=None, **kwargs):
    # Each file's form gets its own element IDs, since several can be on the page at once.
    panel = request.POST.get("panel", "")
    auto_id = f"id_map{panel}_%s" if panel.isdigit() else "id_%s"
    return MappingForm.for_preview(preview, data, auto_id=auto_id, **kwargs)


def describe(found):
    """An Inspection as the upload page shows it: text ready to print, and never more of an
    account number than its last 4 digits."""
    match, details = found.match, found.details
    answer = {
        "label": found.label,
        "activity": found.kind == BatchKind.INVESTMENT_ACTIVITY,
        "rows": len(found.rows),
        "dates": dates.span(found.first_date, found.last_date) if found.rows else "",
        "bank": details.bank,
        "last4": details.last4,
        "account": str(match.account.pk) if match.account else "",
        "reason": match.reason,
        "sure": match.sure,
        "opens_new": match.new,
        "already": found.already,
        "needs_mapping": found.needs_mapping,
        "proven": found.proven,
        "new_account": asdict(found.new_account) if found.new_account else None,
        "balance": "",
        "examples": [],
        "money_in": "",
        "money_out": "",
    }
    if found.kind == BatchKind.TRANSACTIONS:
        answer["money_in"], answer["money_out"] = (
            signed_money(found.money_in),
            signed_money(found.money_out),
        )
        answer["examples"] = [
            {"date": dates.full(day), "text": text, "amount": signed_money(amount)}
            for day, text, amount in found.examples()
        ]
    if details.balance is not None and details.balance_date:
        day = dates.month_day(details.balance_date)
        answer["balance"] = f"{signed_money(details.balance)} on {day}"
    return answer


class ImportIntake(ImportUpload):
    """The upload form alone, for the dialog that opens when a file is dropped on any other
    page (static/js/drop.js)."""

    http_method_names = ["get"]
    template_name = "imports/partials/intake.html"


class ImportUploadFile(ImportUpload):
    """One file of a multi-file upload, answered in JSON for the upload page's script. A file
    that needs mapping answers with the mapping form's HTML, for the script to show and send
    back with the file."""

    http_method_names = ["post"]

    def too_many(self):
        return JsonResponse({"errors": [TOO_MANY_UPLOADS]}, status=429)

    def mapping_form(self, preview, data=None):
        return panel_mapping_form(self.request, preview, data)

    def uploaded(self, batch):
        return JsonResponse(
            {
                "group": str(batch.group_id),
                "review_url": batch.group.get_absolute_url(),
                "rows": batch.row_count,
                "layout": batch.get_parser_display(),
                # So the next file for an account just opened goes into the same one.
                "account": {"id": str(batch.account_id), "name": str(batch.account)},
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
        return JsonResponse({"errors": all_errors(form)}, status=400)


class ImportGroupReview(OwnedObjectMixin, DetailView):
    """Reviews every file of an upload still waiting, on one page (POST confirms them all)."""

    model = ImportGroup
    context_object_name = "group"
    template_name = "imports/import_group.html"

    def get(self, request, *args, **kwargs):
        if "suggested" in request.GET:
            return self.suggested()
        return super().get(request, *args, **kwargs)

    def suggested(self):
        """The rows the AI has something for, printed as on the review. imports.js puts them in
        place, so what was picked or unticked while the AI worked stays."""
        self.object = self.get_object()
        rows = self.waiting_rows().filter(Q(ai_category__isnull=False) | ~Q(ai_merchant_name=""))
        form = ReviewForm(user=self.object.user, rows=list(rows))
        return render(
            self.request, "imports/partials/suggested_rows.html", {"files": form.review_files()}
        )

    def waiting_rows(self):
        return (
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

    def review_form(self, data=None):
        rows = list(self.waiting_rows())
        activity_rows = list(
            PendingInvestmentRow.objects.filter(batch__in=self.object.pending_batches())
            .select_related("batch__account")
            .order_by("batch__created_at", "position")
        )
        batches = {batch.pk: batch for batch in self.object.pending_batches()}
        for batch in batches.values():
            batch.earlier_imports = list(batch.earlier_imports_of_same_file())
            batch.elsewhere = batch.imported_elsewhere(batch.earlier_imports)
        for row in [*rows, *activity_rows]:
            # One object per file, so its rows and its balance start from the same answer.
            row.batch = batches.get(row.batch_id, row.batch)
        return ReviewForm(
            data,
            user=self.object.user,
            rows=rows,
            activity_rows=activity_rows,
            offers=balances.offers(list(batches.values()), rows),
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["batches"] = self.object.batches.select_related("account").order_by("created_at")
        if "form" not in context and self.object.pending_batches().exists():
            context["form"] = self.review_form()
        if "form" in context:
            context["files"] = context["form"].review_files()
        else:
            context["recap"] = recap.for_group(self.object)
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
                closing=form.closing(),
            )
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
            return redirect(self.object)
        count = sum(batch.committed_count for batch in batches)
        saved = sum(1 for batch in batches if batch.closing_date)  # added or replaced
        done = [f"Imported {count} transaction{pluralize(count)}."] if count else []
        if saved:
            done.append(f"Updated {saved} balance{pluralize(saved)}.")
        messages.success(request, " ".join(done) or "Nothing new to import.")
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

    def done_text(self, batch):
        return self.done_message

    def get_context_data(self, **kwargs):
        closes = services.account_to_close(self.object)
        return super().get_context_data(**kwargs, closes=closes)

    def post(self, request, *args, **kwargs):
        batch = self.get_object()
        try:
            batch = self.action(Actor.for_user(request.user), batch)
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
            return redirect(batch)
        if ImportBatch.objects.filter(pk=batch.pk).exists():
            messages.success(request, self.done_text(batch))
            return redirect(self.done_url(batch))
        # It went with the account opened for it.
        messages.success(request, f"{self.done_text(batch)} {batch.account} went too.")
        left = batch.group.batches.exists()
        return redirect(batch.group if left else "import_list")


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

    def done_text(self, batch):
        text = self.done_message if batch.committed_count else "Undid the import."
        if batch.kept_balance:
            text += f" Your balance for {dates.month_day(batch.closing_date)} stays."
        return text

    def get_context_data(self, **kwargs):
        batch = self.object
        return super().get_context_data(
            **kwargs, added_balance=balances.added(batch), kept_balance=batch.kept_balance
        )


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
