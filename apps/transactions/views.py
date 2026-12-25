import uuid
from urllib.parse import urlencode

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import Count, Q, Sum
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.functional import cached_property
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.generic import (
    DeleteView,
    DetailView,
    FormView,
    ListView,
    TemplateView,
    UpdateView,
)
from django.views.generic.detail import SingleObjectMixin

from apps.ai import suggestions
from apps.banking.models import Account
from apps.core.audit import Actor
from apps.core.views import OwnedObjectMixin
from apps.planning.recurring import months_before

from . import labels, oneoffs, search, services, transfers
from .forms import (
    CategoryDeleteForm,
    CategoryForm,
    LabelForm,
    OneOffForm,
    RecategorizeForm,
    RegisteredFlowForm,
    SyncedTransactionForm,
    TransactionFilterForm,
    TransactionForm,
    TransferForm,
    category_choices,
)
from .models import (
    Category,
    CategoryKind,
    MerchantLabel,
    OneOff,
    Transaction,
    transfer_candidates,
)


def safe_next(request, default):
    """The `next` field from a POST, if it points back into this site."""
    target = request.POST.get("next") or request.GET.get("next")
    if target and url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return target
    return default


def at_row(url, transaction):
    """`url` of a list, opened where the transaction's row is. Its own page stays as it is."""
    if url.startswith(transaction.get_absolute_url()):
        return url
    return f"{url.partition('#')[0]}#transaction-{transaction.pk}"


def with_next(url, target):
    return f"{url}?{urlencode({'next': target})}" if target else url


def transaction_page(request, transaction):
    """The transaction's own page, which goes on knowing the list it was opened from (`next`)."""
    url, target = transaction.get_absolute_url(), safe_next(request, "")
    return target if target.startswith(url) else with_next(url, target)


class TransactionPageMixin(OwnedObjectMixin):
    """A page opened from a transaction's own page: `transaction_url` leads back to it."""

    model = Transaction

    def get_context_data(self, **kwargs):
        page = transaction_page(self.request, self.object)
        return {**super().get_context_data(**kwargs), "transaction_url": page}


# --- Categories ---


class CategoryList(ListView):
    template_name = "transactions/category_list.html"

    def get_queryset(self):
        return (
            Category.objects.for_user(self.request.user)
            .in_tree_order()
            .annotate(transaction_count=Count("transactions"))
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        categories = context["object_list"]
        context["groups"] = [
            (label, [c for c in categories if c.kind == kind])
            for kind, label in CategoryKind.choices
            if any(c.kind == kind for c in categories)
        ]
        return context


class CategoryFormMixin:
    """Saves through the service and shows its errors (a duplicate name, a locked kind)."""

    model = Category
    form_class = CategoryForm
    template_name = "transactions/category_form.html"

    def save(self, form):
        raise NotImplementedError

    def form_valid(self, form):
        try:
            category = self.save(form)
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(self.request, f"Saved {category.name}.")
        return redirect("category_list")


class CategoryCreate(CategoryFormMixin, FormView):
    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        return {**kwargs, "user": self.request.user, "instance": Category(user=self.request.user)}

    def save(self, form):
        return services.create_category(Actor.for_user(self.request.user), **form.model_data())


class CategoryUpdate(OwnedObjectMixin, CategoryFormMixin, UpdateView):
    def save(self, form):
        return services.update_category(
            Actor.for_user(self.request.user), self.object, **form.model_data()
        )


class CategoryArchive(OwnedObjectMixin, DetailView):
    """GET confirms, POST toggles: archived categories leave the pickers, not the history."""

    model = Category
    template_name = "transactions/category_confirm_archive.html"

    def post(self, request, *args, **kwargs):
        category = self.get_object()
        services.set_category_archived(
            Actor.for_user(request.user), category, not category.archived
        )
        verb = "Archived" if category.archived else "Restored"
        messages.success(request, f"{verb} {category.name}.")
        return redirect("category_list")


class CategoryDelete(OwnedObjectMixin, SingleObjectMixin, FormView):
    model = Category
    form_class = CategoryDeleteForm
    template_name = "transactions/category_confirm_delete.html"

    def dispatch(self, request, *args, **kwargs):
        self.object = self.get_object()
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "category": self.object}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["transaction_count"] = self.object.transactions.count()
        context["children"] = self.object.children.all()
        return context

    def form_valid(self, form):
        services.delete_category(
            Actor.for_user(self.request.user), self.object, form.cleaned_data["move_to"]
        )
        messages.success(self.request, f"Deleted {self.object.name}.")
        return redirect("category_list")


# --- Transactions ---


# Searches one press away under the box, each showing what can be typed.
SEARCH_SHORTCUTS = ("this month", "last month", "over $100", "uncategorized")


class TransactionList(ListView):
    template_name = "transactions/transaction_list.html"
    paginate_by = 50

    def get_queryset(self):
        self.filter_form = TransactionFilterForm(self.request.GET or None, user=self.request.user)
        transactions = Transaction.objects.for_user(self.request.user).select_related(
            "account", "category", "category__parent"
        )
        self.filtered = self.filter_form.filter(transactions)
        return self.filtered

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["filter_form"] = self.filter_form
        mark_one_offs(self.request.user, context["object_list"])
        context["totals"] = (
            self.filtered.order_by("currency")
            .values("currency")
            .annotate(total=Sum("amount"), count=Count("id"))
        )
        context["categories"] = list(category_choices(self.request.user))
        context["next"] = self.request.get_full_path()
        context["active_filters"] = [
            (label, self._url(changes)) for label, changes in self.filter_form.active()
        ]
        context["shortcuts"] = SEARCH_SHORTCUTS
        context["has_accounts"] = Account.objects.for_user(self.request.user).exists()
        user = self.request.user
        context["ai_suggestion_count"] = suggestions.pending_count(user)
        context["transfer_count"] = len(transfers.possible(user))
        context["ai_queued"] = (
            suggestions.is_ready(user) and suggestions.queued_transactions(user).exists()
        )
        return context

    def _url(self, changes):
        """This list with some of its parameters changed (None takes one away), from page 1."""
        query = self.request.GET.copy()
        for name, value in {**changes, "page": None}.items():
            if value is None:
                query.pop(name, None)
            else:
                query[name] = value
        return f"{self.request.path}?{query.urlencode()}" if query else self.request.path


def mark_one_offs(user, transactions):
    """Sets `one_off_reason` on each of `transactions` (a page of rows): why it's left out of
    forecasts, or None."""
    transactions = list(transactions)
    if not transactions:
        return
    dates = [t.date for t in transactions]
    found = oneoffs.OneOffs.for_user(user, min(dates), max(dates))
    for transaction in transactions:
        transaction.one_off_reason = found.reason(transaction)


class OneOffList(TemplateView):
    """Every one-off in the last 12 months with its reason, totals per month, the trips in those
    months with what each leaves out, and the rows the user kept in, each with Mark / Unmark."""

    template_name = "transactions/one_off_list.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        today = timezone.localdate()
        found = oneoffs.OneOffs.for_user(
            self.request.user, months_before(today, oneoffs.WINDOW_MONTHS), today
        )
        context.update(
            months=found.by_month(),
            totals=found.totals(),
            kept_in=found.kept_in,
            trips=[(trip, found.trip_totals(trip)) for trip in reversed(found.trips)],
            min_amount=oneoffs.MIN_AMOUNT,
            multiple=oneoffs.MULTIPLE,
            next=self.request.get_full_path(),
        )
        return context


class TransactionCreate(FormView):
    form_class = TransactionForm
    template_name = "transactions/transaction_form.html"

    def get_initial(self):
        """`?account=<id>` preselects one of the user's accounts (from an account's page).
        Otherwise it's the one they last typed an entry for, or the only one they have."""
        accounts = Account.objects.for_user(self.request.user)
        try:
            account = accounts.filter(pk=uuid.UUID(self.request.GET.get("account", ""))).first()
        except ValueError:
            account = None
        account = account or services.usual_account(
            self.request.user, accounts.filter(archived=False)
        )
        return {**super().get_initial(), "account": account}

    def get_form_kwargs(self):
        user = self.request.user
        return {**super().get_form_kwargs(), "user": user, "instance": Transaction(user=user)}

    def form_valid(self, form):
        new_account = form.cleaned_data["account"]._state.adding
        try:
            transaction = services.create_transaction(
                Actor.for_user(self.request.user), **form.model_data()
            )
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        also = f" {transaction.account} is now one of your accounts." if new_account else ""
        messages.success(self.request, f"Added {transaction.merchant_name}.{also}")
        return redirect("transaction_list")


class TransactionDetail(OwnedObjectMixin, DetailView):
    model = Transaction

    def get_queryset(self):
        return super().get_queryset().select_related("account", "category", "transfer_pair")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["similar_count"] = services.similar_transactions(self.object).count()
        context.update(label_context(self.object))
        mark_one_offs(self.request.user, [self.object])
        back = safe_next(self.request, "")
        context["back_url"] = at_row(back, self.object) if back else reverse("transaction_list")
        # What each page opened from here does next: come back, with the list still known.
        context["here"] = here = transaction_page(self.request, self.object)
        context["then"] = with_next("", here if back else "")
        context["then_list"] = with_next("", back)
        context["possible_transfer"] = next(
            (pair for pair in transfers.possible(self.request.user) if self.object.pk in pair.ids),
            None,
        )
        return context


def label_context(transaction):
    """Whether the transaction's counterparty can be labelled, their label if any, and the
    form (filled with that label)."""
    chash = labels.counterparty_hash(transaction.raw_description)
    label = (
        MerchantLabel.objects.filter(user=transaction.user_id, counterparty_hash=chash).first()
        if chash
        else None
    )
    return {
        "can_label": bool(chash),
        "person_label": label,
        "label_form": LabelForm(initial={"label": label.label if label else ""}),
    }


class TransactionUpdate(TransactionPageMixin, UpdateView):
    template_name = "transactions/transaction_form.html"

    def get_form_class(self):
        if self.object.is_editable_in_full:
            return TransactionForm
        return SyncedTransactionForm

    def form_valid(self, form):
        try:
            services.update_transaction(
                Actor.for_user(self.request.user), self.object, **form.model_data()
            )
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(self.request, "Transaction saved.")
        return redirect(transaction_page(self.request, self.object))


class TransactionDelete(TransactionPageMixin, DeleteView):
    template_name = "transactions/transaction_confirm_delete.html"

    def form_valid(self, form):
        try:
            services.delete_transaction(Actor.for_user(self.request.user), self.object)
        except ValidationError as error:
            messages.error(self.request, error.messages[0])
            return redirect(transaction_page(self.request, self.object))
        messages.success(self.request, "Transaction deleted.")
        return redirect(safe_next(self.request, reverse("transaction_list")))


class TransactionRecategorize(TransactionPageMixin, SingleObjectMixin, FormView):
    """The category picker on each list row posts here with htmx and gets the row back;
    without JavaScript, GET shows a small form and POST redirects."""

    form_class = RecategorizeForm
    template_name = "transactions/transaction_recategorize.html"

    def dispatch(self, request, *args, **kwargs):
        self.object = self.get_object()
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "transaction": self.object}

    def form_valid(self, form):
        transaction = services.recategorize(
            Actor.for_user(self.request.user), self.object, form.cleaned_data["category"]
        )
        others = services.similar_transactions(transaction).count()
        if self.request.htmx:
            mark_one_offs(self.request.user, [transaction])
            return render(
                self.request,
                "transactions/partials/transaction_row.html",
                {
                    "transaction": transaction,
                    "categories": list(category_choices(self.request.user)),
                    "next": safe_next(self.request, reverse("transaction_list")),
                    "others": others,
                },
            )
        messages.success(self.request, "Category saved.")
        if others:
            url = reverse("transaction_apply_category", args=[transaction.pk])
            return redirect(with_next(url, safe_next(self.request, "")))
        return redirect(safe_next(self.request, transaction.get_absolute_url()))


class TransactionApplyCategory(TransactionPageMixin, DetailView):
    """GET confirms, POST gives this transaction's category to the other transactions from the
    same merchant that the user hasn't categorized themselves."""

    template_name = "transactions/transaction_apply_category.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["others"] = services.similar_transactions(self.object).count()
        context["next"] = safe_next(self.request, "")
        return context

    def post(self, request, *args, **kwargs):
        transaction = self.get_object()
        count = services.apply_category_to_similar(Actor.for_user(request.user), transaction)
        messages.success(
            request,
            f"Moved {count} transaction{'s' if count != 1 else ''} to {transaction.category}.",
        )
        back = safe_next(request, "")
        return redirect(at_row(back, transaction) if back else transaction.get_absolute_url())


class TransactionRegisteredFlow(TransactionPageMixin, SingleObjectMixin, FormView):
    """GET shows how a TFSA, FHSA or RRSP row counts toward contribution room, POST changes
    it (or hands it back to the automatic rule). Other accounts' rows are a 404."""

    form_class = RegisteredFlowForm
    template_name = "transactions/transaction_registered_flow.html"

    def dispatch(self, request, *args, **kwargs):
        self.object = self.get_object()
        if not self.object.is_registered:
            raise Http404("Only TFSA, FHSA and RRSP transactions count toward room.")
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        return super().get_queryset().select_related("account", "category")

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "transaction": self.object}

    def form_valid(self, form):
        services.set_registered_flow(
            Actor.for_user(self.request.user), self.object, form.cleaned_data["flow"]
        )
        messages.success(self.request, "Saved how it counts toward contribution room.")
        return redirect(transaction_page(self.request, self.object))


class TransactionOneOff(TransactionPageMixin, SingleObjectMixin, FormView):
    """GET shows whether a row is one-off spending, POST sets it (the Mark / Unmark buttons
    post here too, with `next`)."""

    form_class = OneOffForm
    template_name = "transactions/transaction_one_off.html"

    def dispatch(self, request, *args, **kwargs):
        self.object = self.get_object()
        return super().dispatch(request, *args, **kwargs)

    def get_initial(self):
        return {"one_off": self.object.one_off}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        mark_one_offs(self.request.user, [self.object])
        context["next"] = safe_next(self.request, "")
        return context

    def form_valid(self, form):
        choice = form.cleaned_data["one_off"]
        services.set_one_off(Actor.for_user(self.request.user), self.object, choice)
        done = {
            OneOff.YES: "Marked as one-off: left out of averages and forecasts.",
            OneOff.NO: "Marked as not one-off: it counts in averages and forecasts.",
            OneOff.AUTO: "Copia works out again whether it's one-off.",
        }
        messages.success(self.request, done[choice])
        return redirect(safe_next(self.request, self.object.get_absolute_url()))


class TransactionTransfer(TransactionPageMixin, SingleObjectMixin, FormView):
    """Marks a transfer between the user's own accounts, optionally linking its other half."""

    form_class = TransferForm
    template_name = "transactions/transaction_transfer.html"

    def dispatch(self, request, *args, **kwargs):
        self.object = self.get_object()
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "candidates": self.candidates}

    @cached_property
    def candidates(self):
        """The rows that could be its other half, the one it's linked to now included."""
        found = transfer_candidates(self.object).values("pk")
        return (
            Transaction.objects.for_user(self.request.user)
            .filter(Q(pk__in=found) | Q(pk=self.object.transfer_pair_id))
            .select_related("account")
        )

    def get_initial(self):
        likely = self.object.transfer_pair or transfers.likely_half(self.object, self.candidates)
        return {**super().get_initial(), "pair": likely}

    def form_valid(self, form):
        pair = form.cleaned_data["pair"]
        left = pair is None and transfer_candidates(self.object).exists()
        try:
            services.mark_transfer(Actor.for_user(self.request.user), self.object, pair)
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        text = "Marked as a transfer."
        if pair is not None:
            text = f"Marked as a transfer, and so is its other half in {pair.account}."
        elif left:
            text += " Nothing was linked to it, so its other half still counts."
        messages.success(self.request, text)
        return redirect(transaction_page(self.request, self.object))


class TransferList(TemplateView):
    """Money that left one of request.user's accounts and reached another, found by
    `transfers.possible`: mark one, mark them all, or say it isn't a transfer. A POST names pairs
    by both IDs and only ever acts on pairs still in that list, so nobody else's rows or a stale
    page can change anything."""

    template_name = "transactions/transfer_list.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["pairs"] = transfers.possible(self.request.user)
        context["days"] = transfers.TRANSFER_DAYS
        return context

    def post(self, request):
        waiting = {pair.key: pair for pair in transfers.possible(request.user)}
        actor = Actor.for_user(request.user)
        dismissed = waiting.get(request.POST.get("dismiss"))
        chosen = request.POST.get("mark")
        shown = request.POST.getlist("pair") if chosen == "all" else [chosen]
        pairs = [waiting[key] for key in dict.fromkeys(shown) if key in waiting]
        if dismissed:
            services.dismiss_transfer(actor, dismissed.out, dismissed.into)
            messages.success(request, "Not a transfer. The app won't suggest those two again.")
        elif pairs:
            count = transfers.mark(actor, pairs)
            messages.success(
                request,
                f"{count} transfer{'s' if count != 1 else ''} marked. Neither side counts as "
                "spending or income.",
            )
        else:
            messages.info(request, "That one isn't waiting any more.")
        return redirect(safe_next(request, reverse("transfer_list")))


class TransactionUnmarkTransfer(TransactionPageMixin, DetailView):
    template_name = "transactions/transaction_confirm_unmark_transfer.html"

    def post(self, request, *args, **kwargs):
        transaction = self.get_object()
        services.unmark_transfer(Actor.for_user(request.user), transaction)
        messages.success(request, "No longer a transfer. Pick a category for it.")
        return redirect(transaction_page(request, transaction))


# --- E-transfer labels ---


class TransactionLabel(TransactionPageMixin, SingleObjectMixin, FormView):
    """ "Label this person" on an e-transfer: the label replaces the merchant of every transfer
    to or from them. GET shows the form on its own page (the detail page embeds it too)."""

    form_class = LabelForm
    template_name = "transactions/transaction_label.html"

    def dispatch(self, request, *args, **kwargs):
        self.object = self.get_object()
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({k: v for k, v in label_context(self.object).items() if k != "label_form"})
        return context

    def get_initial(self):
        label = label_context(self.object)["person_label"]
        return {"label": label.label if label else ""}

    def form_valid(self, form):
        try:
            label, count = services.set_label(
                Actor.for_user(self.request.user), self.object, form.cleaned_data["label"]
            )
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(
            self.request,
            f"Labelled {count} transaction{'s' if count != 1 else ''} as {label.label}. "
            "Pick a category once and it's remembered for this label.",
        )
        return redirect(transaction_page(self.request, self.object))


class LabelList(ListView):
    template_name = "transactions/label_list.html"
    context_object_name = "labels"

    def get_queryset(self):
        return MerchantLabel.objects.for_user(self.request.user).order_by("label")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["rows"] = [
            (label, services.label_rows(label).count(), search.exactly(label.label))
            for label in context["labels"]
        ]
        return context


class LabelUpdate(OwnedObjectMixin, SingleObjectMixin, FormView):
    model = MerchantLabel
    form_class = LabelForm
    template_name = "transactions/label_form.html"

    def dispatch(self, request, *args, **kwargs):
        self.object = self.get_object()
        return super().dispatch(request, *args, **kwargs)

    def get_initial(self):
        return {"label": self.object.label}

    def form_valid(self, form):
        try:
            count = services.rename_label(
                Actor.for_user(self.request.user), self.object, form.cleaned_data["label"]
            )
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(
            self.request, f"Label saved. {count} transaction{'s' if count != 1 else ''} renamed."
        )
        return redirect("label_list")


class LabelDelete(OwnedObjectMixin, DetailView):
    model = MerchantLabel
    template_name = "transactions/label_confirm_delete.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["transaction_count"] = services.label_rows(self.object).count()
        context["back_url"] = safe_next(self.request, reverse("label_list"))
        return context

    def post(self, request, *args, **kwargs):
        label = self.get_object()
        count = services.delete_label(Actor.for_user(request.user), label)
        messages.success(
            request,
            f"Label deleted. {count} transaction{'s' if count != 1 else ''} went back to "
            "the e-transfer wording.",
        )
        return redirect(safe_next(request, reverse("label_list")))
