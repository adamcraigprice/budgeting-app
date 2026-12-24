from datetime import date
from urllib.parse import urlencode

from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.views.generic import (
    DeleteView,
    DetailView,
    FormView,
    TemplateView,
    UpdateView,
    View,
)

from apps.budgets.periods import Period, Span
from apps.core import dates
from apps.core.audit import Actor
from apps.core.views import OwnedObjectMixin
from apps.transactions import oneoffs
from apps.users.services import term_mode_on

from . import scenarios, services
from .contributions import Book as RoomBook
from .forms import (
    ContributionRoomForm,
    IncomePeriodForm,
    NetPayTryForm,
    RecurringExpenseForm,
    ScenarioInput,
    TermForm,
    TermTemplateForm,
    TripForm,
    TuitionYearForm,
)
from .models import (
    ContributionRoom,
    Frequency,
    IncomePeriod,
    RecurringDismissal,
    RecurringExpense,
    RoomKind,
    Term,
    TermKind,
    Trip,
    TuitionYear,
)
from .netpay import NetPay, estimate
from .plan import Planner
from .recurring import audit
from .runway import DEFAULT_TRAILING, TRAILING_MONTHS, runway
from .terms import next_school_term, term_plans


def _month(value):
    """`YYYY-MM` as the first of that month, or None."""
    try:
        return date.fromisoformat(f"{value}-01")
    except (TypeError, ValueError):
        return None


class MonthlyPlan(TemplateView):
    """`?month=YYYY-MM` (this month by default): income and recurring expenses paid that month,
    budgets on top, what's left over, and the cash flow for 12 months from it."""

    template_name = "planning/plan.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        today = timezone.localdate()
        span = Span.containing(Period.MONTHLY, _month(self.request.GET.get("month")) or today)
        planner = Planner(self.request.user)
        url = reverse("plan")
        context.update(
            plan=planner.month(span.start),
            cash_flow=planner.cash_flow(span.start),
            span=span,
            previous_url=f"{url}?month={span.previous().start:%Y-%m}",
            next_url=f"{url}?month={span.next().start:%Y-%m}",
            current_url=None if span.relative_name else url,
            budgets_url=f"{reverse('budget_list')}?view=monthly&date={span.start.isoformat()}",
            has_items=bool(planner.incomes or planner.expenses or planner.funds.active),
            today=today,
        )
        return context


class PlanItems(TemplateView):
    """Every income period and recurring expense, ended ones too (with their term in term
    mode)."""

    template_name = "planning/items.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        planner = Planner(self.request.user)
        context.update(
            incomes=planner.incomes,
            expenses=planner.expenses,
            term_mode=term_mode_on(self.request.user),
        )
        return context


class Terms(TemplateView):
    """Term mode's page: every co-op and school term with its plan, the school term under way
    or next first. With term mode off it says so; saved terms are still listed."""

    template_name = "planning/terms.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        include = oneoffs.wants_included(self.request.GET)
        plans = term_plans(self.request.user, timezone.localdate(), include_one_offs=include)
        context.update(
            term_mode=term_mode_on(self.request.user),
            plans=plans,
            school=next_school_term(plans),
            one_offs=next((p.one_offs for p in plans if p.one_offs is not None), None),
            one_offs_url=oneoffs.switch_url(self.request),
        )
        return context


class TermDetail(OwnedObjectMixin, DetailView):
    """One term's plan: income and expenses in it (linked ones marked), month by month, and
    for a school term the savings when it starts, whether they last and a weekly allowance."""

    model = Term
    template_name = "planning/term_detail.html"
    context_object_name = "term"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        include = oneoffs.wants_included(self.request.GET)
        plans = term_plans(
            user, timezone.localdate(), Term.objects.for_user(user), include_one_offs=include
        )
        context.update(
            plan=next(p for p in plans if p.term.pk == self.object.pk),
            term_mode=term_mode_on(user),
            one_offs_url=oneoffs.switch_url(self.request),
        )
        return context


class TermCreate(FormView):
    """A new term from the co-op or school template (`kind` in the URL)."""

    template_name = "planning/term_create.html"
    form_class = TermTemplateForm

    def dispatch(self, request, *args, **kwargs):
        if kwargs["kind"] not in TermKind.values:
            raise Http404
        self.kind = kwargs["kind"]
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "kind": self.kind}

    def get_context_data(self, **kwargs):
        return {
            **super().get_context_data(**kwargs),
            "kind": TermKind(self.kind),
            "term_mode": term_mode_on(self.request.user),
        }

    def form_valid(self, form):
        data = {k: v for k, v in form.cleaned_data.items() if v not in (None, "")}
        try:
            term, items = services.create_term_from_template(
                Actor.for_user(self.request.user), kind=self.kind, **data
            )
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        added = f" with {len(items)} item{'s' if len(items) != 1 else ''}" if items else ""
        messages.success(self.request, f"Saved {term.name}{added}.")
        return redirect(term)


class Recurring(TemplateView):
    """The Bills page: recurring expenses and subscriptions that haven't ended with their charges
    (last charge, next date, price change, no charge lately), their monthly totals, and the
    recurring charges detected in 13 months of transactions, to confirm or dismiss."""

    template_name = "planning/recurring.html"

    def get_context_data(self, **kwargs):
        return {
            **super().get_context_data(**kwargs),
            "audit": audit(self.request.user, timezone.localdate()),
        }


class CandidateForm(forms.Form):
    merchant_key = forms.CharField(max_length=100)
    is_subscription = forms.BooleanField(required=False)


class CandidateAction(View):
    """POST only: acts on one of request.user's detected candidates, found again from their
    own transactions by merchant key (nothing else posted is trusted)."""

    http_method_names = ["post"]

    def post(self, request):
        form = CandidateForm(request.POST)
        candidate = None
        if form.is_valid():
            candidate = audit(request.user, timezone.localdate()).candidate(
                form.cleaned_data["merchant_key"]
            )
        if candidate is None:
            messages.error(request, "That charge isn't on offer any more.")
            return redirect("recurring")
        try:
            self.act(Actor.for_user(request.user), candidate, form.cleaned_data)
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        return redirect("recurring")


class RecurringConfirm(CandidateAction):
    def act(self, actor, candidate, data):
        expense = services.confirm_detected(
            actor, candidate, is_subscription=data["is_subscription"]
        )
        messages.success(
            self.request,
            f"Added {expense.label} to your plan: ${expense.amount:,} "
            f"{expense.get_frequency_display().lower()} from {dates.full(expense.start_date)}.",
        )


class RecurringDismiss(CandidateAction):
    def act(self, actor, candidate, data):
        services.dismiss_detected(actor, candidate)
        messages.success(self.request, f"Dismissed {candidate.merchant_name}.")


class RecurringRestore(OwnedObjectMixin, DeleteView):
    """GET: a confirm page; POST: offers a dismissed merchant again."""

    model = RecurringDismissal
    template_name = "planning/recurring_restore.html"
    context_object_name = "dismissal"

    def get_form_class(self):
        return forms.Form

    def form_valid(self, form):
        services.restore_dismissed(Actor.for_user(self.request.user), self.object)
        messages.success(self.request, f"{self.object.merchant_name} can be offered again.")
        return redirect("recurring")


class NetPayEstimate(TemplateView):
    """`?year=YYYY` (this year by default): the year's gross income periods after estimated
    tax, CPP and EI, tuition years, and `?gross=` to try any amount for that year."""

    template_name = "planning/net_pay.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        this_year = timezone.localdate().year
        try:
            year = int(self.request.GET.get("year", this_year))
        except ValueError:
            year = this_year
        year = min(max(year, 2000), 2100)
        net_pay = NetPay(self.request.user)
        form = NetPayTryForm(self.request.GET or None)
        trial = None
        if form.is_bound and form.is_valid() and form.cleaned_data["gross"] is not None:
            trial = estimate(form.cleaned_data["gross"], year)
        url = reverse("net_pay")
        context.update(
            year=year,
            estimate=net_pay.year(year),
            gross_items=[
                i for i in net_pay.incomes if i.total_between(date(year, 1, 1), date(year, 12, 31))
            ],
            tuition_years=list(TuitionYear.objects.for_user(self.request.user)),
            form=form,
            trial=trial,
            previous_url=f"{url}?year={year - 1}",
            next_url=f"{url}?year={year + 1}",
            current_url=None if year == this_year else url,
        )
        return context


class Runway(TemplateView):
    """`?months=3|6|12` (3 by default): how long liquid savings last at the average spending of
    that many full months, with planned income, without it, and counting investments too."""

    template_name = "planning/runway.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        try:
            months = int(self.request.GET.get("months", DEFAULT_TRAILING))
        except ValueError:
            months = DEFAULT_TRAILING
        include = oneoffs.wants_included(self.request.GET)
        result = runway(self.request.user, timezone.localdate(), months, include)
        url = reverse("runway")
        context.update(
            runway=result,
            choices=[(n, f"{n} months", _runway_url(url, n, include)) for n in TRAILING_MONTHS],
            one_offs_url=oneoffs.switch_url(self.request),
        )
        return context


def _runway_url(url, months, include):
    params = {}
    if months != DEFAULT_TRAILING:
        params["months"] = months
    if include:
        params["one_offs"] = oneoffs.INCLUDE
    return f"{url}?{urlencode(params)}" if params else url


class Scenarios(TemplateView):
    """A what-if for request.user, from the query string (scenarios.query writes it, so the
    chat links here with its inputs filled in): `months=3|6|12` (6 by default) and up to
    eight changes `l0-kind`, `l0-category`, ... Every choice lists request.user's own
    categories, expenses and income only, so another user's id fails validation. Computed on
    the fly; nothing is saved."""

    template_name = "planning/scenarios.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user, today = self.request.user, timezone.localdate()
        entry = ScenarioInput(user, self.request.GET)
        include = oneoffs.wants_included(self.request.GET)
        result = error = None
        if entry.is_valid():
            try:
                result = scenarios.simulate(
                    user, entry.levers, today, entry.months, include_one_offs=include
                )
            except scenarios.ScenarioError as problem:
                error = problem.message
        elif "months" in self.request.GET and not entry.bound:
            error = "Pick a change first, then press See the scenario."
        spans = scenarios.window(today, entry.months)
        context.update(
            entry=entry,
            result=result,
            error=error,
            horizons=scenarios.HORIZONS,
            include_one_offs=include,
            one_offs_url=oneoffs.switch_url(self.request),
            first=spans[0],
            last=spans[-1],
        )
        return context


class ContributionRoomPage(TemplateView):
    """TFSA, FHSA and RRSP room for request.user: this year's room, contributions, what's left
    and any warning per account type, then every year's figures (entered or estimated)."""

    template_name = "planning/contributions.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        book = RoomBook(self.request.user, timezone.localdate())
        context.update(
            book=book,
            sections=book.shown,
            others=[k for k in book.kinds.values() if not k.shown],
        )
        return context


class ItemFormMixin:
    """Create and edit views for one planning model; subclasses set `noun` and the services."""

    template_name = "planning/item_form.html"
    success_url_name = "plan_items"
    has_term = False  # income and expenses can link to a term in term mode

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        if self.has_term:
            kwargs["terms"] = term_mode_on(self.request.user)
        return kwargs

    def get_initial(self):
        initial = super().get_initial()
        if self.has_term and self.request.GET.get("term"):
            initial["term"] = self.request.GET["term"]  # the form lists only the user's terms
        return initial

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs), "noun": self.noun}

    def get_success_url_name(self, item):
        return self.success_url_name

    def form_valid(self, form):
        try:
            item = self.save(form)
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(self.request, f"Saved {item.label}.")
        if self.has_term and item.term_id and term_mode_on(self.request.user):
            return redirect(item.term)
        return redirect(self.get_success_url_name(item))


class CreateMixin(ItemFormMixin):
    def get_form_kwargs(self):
        user = self.request.user
        return {**super().get_form_kwargs(), "user": user, "instance": self.model(user=user)}

    def save(self, form):
        return self.create_item(Actor.for_user(self.request.user), **form.model_data())


class UpdateMixin(OwnedObjectMixin, ItemFormMixin):
    def save(self, form):
        return self.update_item(Actor.for_user(self.request.user), self.object, **form.model_data())


class DeleteMixin(OwnedObjectMixin):
    template_name = "planning/item_confirm_delete.html"
    success_url_name = "plan_items"

    def get_form_class(self):
        return forms.Form  # the confirm button only, not the model form

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs), "noun": self.noun}

    def get_success_url_name(self, item):
        return self.success_url_name

    def form_valid(self, form):
        self.delete_item(Actor.for_user(self.request.user), self.object)
        messages.success(self.request, f"Deleted {self.object.label}.")
        return redirect(self.get_success_url_name(self.object))


class IncomeViews:
    model = IncomePeriod
    form_class = IncomePeriodForm
    noun = "income"
    has_term = True
    create_item = staticmethod(services.create_income)
    update_item = staticmethod(services.update_income)
    delete_item = staticmethod(services.delete_income)


class ExpenseViews:
    """Opened from the Bills page (`?from=bills`), these go back there."""

    model = RecurringExpense
    form_class = RecurringExpenseForm
    noun = "recurring expense"
    has_term = True
    create_item = staticmethod(services.create_expense)
    update_item = staticmethod(services.update_expense)
    delete_item = staticmethod(services.delete_expense)

    @property
    def from_bills(self):
        return self.request.GET.get("from") == "bills"

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs), "from_bills": self.from_bills}

    def get_success_url_name(self, item):
        # Bills doesn't list a one-off or an ended expense: after saving one, show where it is.
        listed = item.frequency != Frequency.ONCE and not item.has_ended(timezone.localdate())
        return "recurring" if self.from_bills and listed else "plan_items"


class TuitionViews:
    model = TuitionYear
    form_class = TuitionYearForm
    noun = "tuition"
    success_url_name = "net_pay"
    create_item = staticmethod(services.create_tuition)
    update_item = staticmethod(services.update_tuition)
    delete_item = staticmethod(services.delete_tuition)


class IncomeCreate(IncomeViews, CreateMixin, FormView):
    pass


class IncomeUpdate(IncomeViews, UpdateMixin, UpdateView):
    pass


class IncomeDelete(IncomeViews, DeleteMixin, DeleteView):
    pass


class ExpenseCreate(ExpenseViews, CreateMixin, FormView):
    pass


class ExpenseUpdate(ExpenseViews, UpdateMixin, UpdateView):
    pass


class ExpenseDelete(ExpenseViews, DeleteMixin, DeleteView):
    pass


class TuitionCreate(TuitionViews, CreateMixin, FormView):
    template_name = "planning/tuition_form.html"

    def get_initial(self):
        return {"year": timezone.localdate().year}


class TuitionUpdate(TuitionViews, UpdateMixin, UpdateView):
    template_name = "planning/tuition_form.html"


class TuitionDelete(TuitionViews, DeleteMixin, DeleteView):
    template_name = "planning/tuition_confirm_delete.html"


class RoomViews:
    model = ContributionRoom
    form_class = ContributionRoomForm
    noun = "contribution room"
    success_url_name = "contribution_room"
    create_item = staticmethod(services.create_room)
    update_item = staticmethod(services.update_room)
    delete_item = staticmethod(services.delete_room)


class RoomCreate(RoomViews, CreateMixin, FormView):
    """`?kind=tfsa|fhsa|rrsp&year=YYYY` fill in the form (this year by default)."""

    template_name = "planning/room_form.html"

    def get_initial(self):
        initial = {"year": timezone.localdate().year}
        if self.request.GET.get("kind") in RoomKind.values:
            initial["kind"] = self.request.GET["kind"]
        try:
            year = int(self.request.GET.get("year", ""))
        except ValueError:
            year = None
        if year and 2009 <= year <= 2100:
            initial["year"] = year
        return initial


class RoomUpdate(RoomViews, UpdateMixin, UpdateView):
    template_name = "planning/room_form.html"


class RoomDelete(RoomViews, DeleteMixin, DeleteView):
    template_name = "planning/room_confirm_delete.html"


class TermViews:
    model = Term
    form_class = TermForm
    noun = "term"
    success_url_name = "terms"
    create_item = staticmethod(services.create_term)
    update_item = staticmethod(services.update_term)
    delete_item = staticmethod(services.delete_term)


class TermUpdate(TermViews, UpdateMixin, UpdateView):
    template_name = "planning/term_form.html"

    def form_valid(self, form):
        try:
            term = self.save(form)
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(self.request, f"Saved {term.name}.")
        return redirect(term)


class TermDelete(TermViews, DeleteMixin, DeleteView):
    template_name = "planning/term_confirm_delete.html"


class TripList(TemplateView):
    """request.user's trips, newest first, each with the spending it leaves out of forecasts."""

    template_name = "planning/trips.html"

    def get_context_data(self, **kwargs):
        from apps.transactions.oneoffs import OneOffs

        context = super().get_context_data(**kwargs)
        trips = sorted(
            Trip.objects.for_user(self.request.user),
            key=lambda t: (t.start_date, t.end_date, t.name),
            reverse=True,
        )
        rows = []
        if trips:
            found = OneOffs.for_user(
                self.request.user,
                min(t.start_date for t in trips),
                max(t.end_date for t in trips),
            )
            for trip in trips:
                rows.append((trip, found.trip_totals(trip)))
        context.update(rows=rows, today=timezone.localdate())
        return context


class TripViews:
    model = Trip
    form_class = TripForm
    noun = "trip"
    success_url_name = "trip_list"
    create_item = staticmethod(services.create_trip)
    update_item = staticmethod(services.update_trip)
    delete_item = staticmethod(services.delete_trip)


class TripCreate(TripViews, CreateMixin, FormView):
    template_name = "planning/trip_form.html"


class TripUpdate(TripViews, UpdateMixin, UpdateView):
    template_name = "planning/trip_form.html"


class TripDelete(TripViews, DeleteMixin, DeleteView):
    template_name = "planning/trip_confirm_delete.html"
