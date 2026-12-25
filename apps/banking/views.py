from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import redirect
from django.template.defaultfilters import pluralize
from django.utils import timezone
from django.views.generic import (
    DeleteView,
    DetailView,
    FormView,
    ListView,
    TemplateView,
    UpdateView,
)
from django.views.generic.detail import SingleObjectMixin

from apps.core import fx
from apps.core.audit import Actor
from apps.core.money import Currency
from apps.core.views import OwnedObjectMixin
from apps.plaid_sync.models import HoldingsStatus
from apps.planning import contributions as contributions_module

from . import derive, merge, returns, services
from .forms import (
    AccountForm,
    BalanceForm,
    HoldingRowFormSet,
    HoldingsDateForm,
    MergeForm,
    NewAccountForm,
)
from .models import (
    INVESTMENT_GROUPS,
    Account,
    AccountGroup,
    BalanceSnapshot,
    HoldingSnapshot,
    HoldingSource,
    SecurityType,
)


class AccountList(ListView):
    template_name = "banking/account_list.html"

    def get_queryset(self):
        accounts = Account.objects.for_user(self.request.user).with_latest_balance()
        if not self.show_archived:
            accounts = accounts.filter(archived=False)
        return accounts

    @property
    def show_archived(self):
        return self.request.GET.get("archived") == "1"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Names are encrypted, so they sort here rather than in the database.
        accounts = sorted(context["object_list"], key=lambda a: a.name.casefold())
        add_cad(accounts, "latest_balance", "latest_balance_date")
        context["groups"] = [
            (label, [a for a in accounts if a.group == group])
            for group, label in AccountGroup.choices
            if any(a.group == group for a in accounts)
        ]
        context["show_archived"] = self.show_archived
        context["archived_count"] = (
            Account.objects.for_user(self.request.user).filter(archived=True).count()
        )
        return context


class AccountCreate(FormView):
    form_class = NewAccountForm
    template_name = "banking/account_form.html"

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "user": self.request.user}

    def form_valid(self, form):
        account = services.create_account(
            Actor.for_user(self.request.user),
            opening_balance=form.cleaned_data["opening_balance"],
            balance_date=form.cleaned_data["balance_date"],
            **form.model_data(),
        )
        messages.success(self.request, f"Added {account.name}.")
        return redirect(account)


class AccountDetail(OwnedObjectMixin, DetailView):
    model = Account

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        account = self.object
        context["balances"] = add_cad(list(account.balances.all()), "balance", "date")
        context["balance_form"] = BalanceForm()
        context["is_investment"] = account.group in INVESTMENT_GROUPS
        context["can_merge"] = not account.archived and merge.merge_targets(account).exists()
        context.update(holdings_summary(account))
        context["returns"] = returns.account_return(account) if context["is_investment"] else None
        context["can_enter_holdings"] = services.can_enter_holdings(account)
        # What a derived snapshot may get wrong: replayed again here, as it isn't stored.
        context["holdings_issues"] = (
            derive.replay(derive.ledger(account)).issues
            if context["holdings_source"] == HoldingSource.DERIVED
            else []
        )
        item = account.plaid_item
        context["holdings_unavailable"] = bool(
            item and item.holdings_status == HoldingsStatus.UNAVAILABLE
        )
        context["investment_transactions"] = account.investment_transactions.select_related(
            "security"
        )[:RECENT_INVESTMENT_TRANSACTIONS]
        year = timezone.localdate().year
        contributions = account.investment_transactions.filter(
            is_contribution=True, date__year=year
        )
        context["contribution_year"] = year
        context["contributions"] = totals_by_currency(contributions, "amount")
        if account.type in contributions_module.KINDS:
            book = contributions_module.Book(self.request.user, timezone.localdate())
            context["room"] = book[account.type]
            # Where this account's contributions come from (contributions.movements): Plaid's
            # investment activity from its first row, else the account's own transactions.
            context["activity_since"] = (
                account.investment_transactions.order_by("date")
                .values_list("date", flat=True)
                .first()
            )
        return context


RECENT_INVESTMENT_TRANSACTIONS = 20


class InvestmentReturns(TemplateView):
    """What each investment account earned on the money put into it, and in total (CAD)."""

    template_name = "banking/returns.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["total"] = returns.for_user(self.request.user)
        return context


def holdings_summary(account):
    """The account's newest holdings snapshot (largest first) and its totals per currency."""
    latest = account.holdings.order_by("-date").values_list("date", flat=True).first()
    rows = (
        account.holdings.filter(date=latest).select_related("security").order_by("-value")
        if latest
        else HoldingSnapshot.objects.none()
    )
    listed = list(rows)
    for row in listed:
        # Unrealized gain on what's held now, in the holding's currency (cash has none).
        row.gain = (
            None
            if row.book_cost is None or row.security.type == SecurityType.CASH
            else row.value - row.book_cost
        )
    totals = totals_by_currency(rows, "value")
    book_costs = dict(totals_by_currency(rows.exclude(book_cost=None), "book_cost"))
    rates = fx.rates_for([latest] if any(c != Currency.CAD for c, _ in totals) else [])
    holdings_totals = [
        (
            currency,
            total,
            None if currency == Currency.CAD else rates.to_cad(total, currency, latest),
        )
        for currency, total in totals
    ]
    # A day's rows are all from one source (each save replaces the day).
    source = rows.values_list("source", flat=True).first() if latest else None
    return {
        "holdings_date": latest,
        "holdings": listed,
        "holdings_gain": any(row.gain is not None for row in listed),
        "holdings_source": source,
        "holdings_manual": source == HoldingSource.MANUAL,
        "holdings_book_cost": bool(book_costs),
        # [(currency, total, CAD equivalent or None)]
        "holdings_totals": holdings_totals,
        # [(currency, total, CAD equivalent or None, book cost total or None)]
        "holdings_footer": [
            (currency, total, cad, book_costs.get(currency))
            for currency, total, cad in holdings_totals
        ],
        "unallocated": unallocated(account, holdings_totals) if latest else None,
    }


def unallocated(account, holdings_totals):
    """The account's newest balance less its holdings, in the account's currency: cash, or
    holdings left out of a hand-entered snapshot. None without a balance, or when a holding
    can't be converted (a CAD account converts at the snapshot's rate; a USD account only
    when every holding is in USD)."""
    balance = account.balances.order_by("-date").first()
    if balance is None:
        return None
    held = Decimal(0)
    for currency, total, cad in holdings_totals:
        if currency == account.currency:
            held += total
        elif account.currency == Currency.CAD and cad is not None:
            held += cad
        else:
            return None
    return {"balance": balance, "held": held, "difference": balance.balance - held}


def add_cad(objects, amount_attr, date_attr):
    """Sets `<amount_attr>_cad` on each object: the amount in CAD at the Bank of Canada rate for
    its date when its currency isn't CAD, else None (also when there's no amount or no rate)."""

    def needs_rate(obj):
        return obj.currency != Currency.CAD and getattr(obj, amount_attr) is not None

    rates = fx.rates_for(getattr(obj, date_attr) for obj in objects if needs_rate(obj))
    for obj in objects:
        cad = None
        if needs_rate(obj):
            cad = rates.to_cad(getattr(obj, amount_attr), obj.currency, getattr(obj, date_attr))
        setattr(obj, f"{amount_attr}_cad", cad)
    return objects


def totals_by_currency(rows, field):
    """[(currency, total)] in currency order, summed in Python as Decimal."""
    totals = {}
    for currency, amount in rows.values_list("currency", field):
        totals[currency] = totals.get(currency, Decimal(0)) + amount
    return sorted(totals.items())


class AccountUpdate(OwnedObjectMixin, UpdateView):
    model = Account
    form_class = AccountForm

    def form_valid(self, form):
        try:
            services.update_account(
                Actor.for_user(self.request.user), self.object, **form.model_data()
            )
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(self.request, "Account saved.")
        return redirect(self.object)


class AccountArchive(OwnedObjectMixin, DetailView):
    """GET confirms, POST toggles: archived accounts leave the list but keep their history."""

    model = Account
    template_name = "banking/account_confirm_archive.html"

    def post(self, request, *args, **kwargs):
        account = self.get_object()
        services.set_archived(Actor.for_user(request.user), account, not account.archived)
        verb = "Archived" if account.archived else "Restored"
        messages.success(request, f"{verb} {account.name}.")
        return redirect("account_list") if account.archived else redirect(account)


class AccountMerge(OwnedObjectMixin, SingleObjectMixin, FormView):
    """GET explains and picks the Plaid account, POST merges this manual account into it."""

    model = Account
    form_class = MergeForm
    template_name = "banking/account_merge.html"

    def dispatch(self, request, *args, **kwargs):
        self.object = self.get_object()
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "targets": merge.merge_targets(self.object)}

    def form_valid(self, form):
        target = form.cleaned_data["target"]
        try:
            result = merge.merge_into_plaid(Actor.for_user(self.request.user), self.object, target)
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(
            self.request,
            f"Moved {result.moved} transaction{pluralize(result.moved)} into {target.name}"
            f" ({result.merged} matched rows Plaid had synced and became one)."
            f" {self.object.name} is archived.",
        )
        return redirect(target)


class BalanceCreate(OwnedObjectMixin, SingleObjectMixin, FormView):
    model = Account
    form_class = BalanceForm
    template_name = "banking/balance_form.html"

    def dispatch(self, request, *args, **kwargs):
        self.object = self.get_object()
        return super().dispatch(request, *args, **kwargs)

    def get_initial(self):
        """Today, or `?date=`: the day of an import's balance, from its page."""
        asked = HoldingsDateForm(self.request.GET)
        return {"date": asked.cleaned_data["date"]} if asked.is_valid() else {}

    def form_valid(self, form):
        services.record_balance(
            Actor.for_user(self.request.user),
            self.object,
            form.cleaned_data["date"],
            form.cleaned_data["balance"],
        )
        messages.success(self.request, "Balance saved.")
        return redirect(self.object)


class HoldingsEdit(OwnedObjectMixin, SingleObjectMixin, FormView):
    """Enter or edit an investment account's holdings by hand for one date. The rows start as
    the newest snapshot on or before that date; saving replaces the date's snapshot."""

    model = Account
    form_class = HoldingsDateForm
    template_name = "banking/holdings_form.html"

    def dispatch(self, request, *args, **kwargs):
        self.object = self.get_object()
        if not services.can_enter_holdings(self.object):
            messages.error(request, "This account's holdings come from Plaid.")
            return redirect(self.object)
        return super().dispatch(request, *args, **kwargs)

    def load_date(self):
        form = HoldingsDateForm(self.request.GET)
        if "date" in self.request.GET and form.is_valid():
            return form.cleaned_data["date"]
        return timezone.localdate()

    def get_initial(self):
        return {"date": self.load_date()}

    def initial_rows(self, day):
        latest = (
            self.object.holdings.filter(date__lte=day)
            .order_by("-date")
            .values_list("date", flat=True)
            .first()
        )
        rows = self.object.holdings.filter(date=latest).select_related("security")
        return latest, [
            {
                "name": row.security.name,
                "ticker": row.security.ticker,
                "type": row.security.type,
                "quantity": row.quantity.normalize(),
                "price": row.price.normalize() if row.price is not None else None,
                "value": row.value,
                "currency": row.currency,
            }
            for row in rows
        ]

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if "rows" not in context:
            day = self.load_date()
            loaded, initial = self.initial_rows(day)
            context["rows"] = HoldingRowFormSet(initial=initial, currency=self.object.currency)
            context["loaded_date"] = loaded
        context["account"] = self.object
        context["load_date"] = self.load_date()
        return context

    def post(self, request, *args, **kwargs):
        form = self.get_form()
        rows = HoldingRowFormSet(request.POST, currency=self.object.currency)
        if not (form.is_valid() and rows.is_valid()):
            return self.render_to_response(self.get_context_data(form=form, rows=rows))
        day = form.cleaned_data["date"]
        try:
            saved = services.replace_manual_holdings(
                Actor.for_user(request.user), self.object, day, rows.rows()
            )
        except ValidationError as error:
            form.add_error(None, error)
            return self.render_to_response(self.get_context_data(form=form, rows=rows))
        if saved:
            messages.success(request, f"Saved {len(saved)} holding{pluralize(len(saved))}.")
        else:
            messages.success(request, f"Removed the holdings for {day}.")
        return redirect(self.object)


class BalanceDelete(OwnedObjectMixin, DeleteView):
    model = BalanceSnapshot
    template_name = "banking/balance_confirm_delete.html"

    def form_valid(self, form):
        account = self.object.account
        services.delete_balance(Actor.for_user(self.request.user), self.object)
        messages.success(self.request, "Balance deleted.")
        return redirect(account)
