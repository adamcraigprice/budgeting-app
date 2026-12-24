"""Term mode's services and pages: templates, the Terms and term pages, links from income and
expenses, and turning term mode off."""

from datetime import date
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse

from apps.banking import services as banking
from apps.core.audit import Actor
from apps.core.models import AuditEvent
from apps.planning import services
from apps.planning.models import IncomePeriod, RecurringExpense, Term
from apps.transactions import services as transactions
from apps.transactions.models import Category
from apps.users.services import set_term_mode

pytestmark = pytest.mark.django_db

TODAY = date(2026, 10, 15)


@pytest.fixture
def on(alice):
    set_term_mode(Actor.for_user(alice), True)
    return alice


@pytest.fixture
def today(monkeypatch):
    monkeypatch.setattr("apps.planning.views.timezone.localdate", lambda: TODAY)
    return TODAY


def make_term(user, kind="school", name="Winter 2027", start="2027-01-04", end="2027-04-30"):
    term = Term.objects.create(user=user, kind=kind, name=name, start_date=start, end_date=end)
    term.refresh_from_db()
    return term


def school_template(**extra):
    return {
        "name": "Winter 2027",
        "start_date": "2027-01-04",
        "end_date": "2027-04-30",
        "pay": "300",
        "pay_basis": "net",
        "pay_frequency": "biweekly",
        "rent": "800",
        "tuition": "4000",
        **extra,
    }


class TestTemplates:
    def test_school_template_makes_linked_items(self, alice):
        term, items = services.create_term_from_template(
            Actor.for_user(alice),
            kind="school",
            name="Winter 2027",
            start_date=date(2027, 1, 4),
            end_date=date(2027, 4, 30),
            pay=Decimal("300"),
            rent=Decimal("800"),
            tuition=Decimal("4000"),
        )
        pay, rent, tuition = items
        assert all(item.term == term for item in items)
        assert (pay.label, pay.kind, pay.basis, pay.frequency) == (
            "Part-time pay, Winter 2027",
            "side",
            "net",
            "biweekly",
        )
        assert (pay.start_date, pay.end_date) == (date(2027, 1, 4), date(2027, 4, 30))
        assert (rent.label, rent.frequency, rent.category.name) == (
            "Rent, Winter 2027",
            "monthly",
            "Rent",
        )
        assert (tuition.frequency, tuition.amount, tuition.category.name) == (
            "once",
            Decimal("4000"),
            "Education",
        )
        objects = set(
            AuditEvent.objects.filter(user=alice, action="create").values_list(
                "object_type", flat=True
            )
        )
        assert {"planning.term", "planning.incomeperiod", "planning.recurringexpense"} <= objects

    def test_coop_template_is_gross_coop_pay_and_never_tuition(self, alice):
        Category.objects.filter(user=alice, name="Rent").update(archived=True)
        term, items = services.create_term_from_template(
            Actor.for_user(alice),
            kind="coop",
            name="Co-op at Shopify",
            start_date=date(2027, 1, 4),
            end_date=date(2027, 4, 30),
            pay=Decimal("3000"),
            rent=Decimal("795"),
            tuition=Decimal("1"),
        )
        pay, rent = items
        assert (pay.label, pay.kind, pay.basis) == ("Co-op at Shopify", "coop", "gross")
        assert rent.category is None  # no active Rent category
        assert term.kind == "coop"

    def test_template_with_no_amounts_makes_only_the_term(self, alice):
        term, items = services.create_term_from_template(
            Actor.for_user(alice),
            kind="school",
            name="Fall",
            start_date=date(2027, 9, 1),
            end_date=date(2027, 12, 20),
        )
        assert items == [] and Term.objects.get(user=alice) == term

    def test_bad_dates_save_nothing(self, alice):
        with pytest.raises(ValidationError):
            services.create_term_from_template(
                Actor.for_user(alice),
                kind="school",
                name="Backwards",
                start_date=date(2027, 4, 30),
                end_date=date(2027, 1, 4),
                rent=Decimal("800"),
            )
        assert not Term.objects.exists() and not RecurringExpense.objects.exists()

    def test_cannot_write_for_another_user(self, alice, bob):
        from django.core.exceptions import PermissionDenied

        with pytest.raises(PermissionDenied):
            services.create_term_from_template(
                Actor.for_user(bob),
                kind="coop",
                name="X",
                start_date=date(2027, 1, 4),
                end_date=date(2027, 4, 30),
                user=alice,
            )


class TestModel:
    def test_name_is_encrypted_at_rest(self, alice):
        from django.db import connection

        term = make_term(alice, name="Co-op at Shopify")
        with connection.cursor() as cursor:
            cursor.execute("SELECT name FROM planning_term WHERE id = %s", [term.pk.hex])
            stored = cursor.fetchone()[0]
        assert "Shopify" not in stored

    def test_end_before_start(self, alice):
        term = Term(
            user=alice, kind="coop", name="X", start_date="2027-02-01", end_date="2027-01-01"
        )
        with pytest.raises(ValidationError) as error:
            term.full_clean()
        assert "end_date" in error.value.message_dict

    def test_an_item_cant_link_to_another_users_term(self, alice, bob):
        theirs = make_term(alice)
        item = IncomePeriod(user=bob, label="Bob's", amount="1", term=theirs)
        with pytest.raises(ValidationError) as error:
            item.full_clean()
        assert "term" in error.value.message_dict

    def test_deleting_a_term_keeps_its_items(self, alice):
        term = make_term(alice)
        item = IncomePeriod.objects.create(user=alice, label="Job", amount="1", term=term)
        services.delete_term(Actor.for_user(alice), term)
        item.refresh_from_db()
        assert item.term is None


class TestTermsPage:
    def test_off_says_so_and_still_lists_saved_terms(self, client, alice, today):
        make_term(alice)
        client.force_login(alice)
        page = client.get(reverse("terms")).content.decode()
        assert "Term mode is off" in page and "Your terms are kept below" in page
        assert "Winter 2027" in page and "Add a co-op term" not in page

    def test_empty(self, client, on, today):
        client.force_login(on)
        page = client.get(reverse("terms")).content.decode()
        assert "No terms yet" in page and reverse("term_create", args=["coop"]) in page

    def test_lists_my_terms_with_the_school_term_first(self, client, on, bob, today):
        make_term(on, kind="coop", name="Fall co-op", start="2026-09-01", end="2026-12-31")
        make_term(on)
        make_term(bob, name="Bob's term")
        client.force_login(on)
        page = client.get(reverse("terms")).content.decode()
        assert page.index('id="school-plan"') < page.index("<table>")
        assert "Fall co-op" in page and "Winter 2027" in page and "Bob" not in page
        assert "Savings at the start need your" in page  # no accounts yet
        assert "The co-op before it" in page


class TestSchoolPlanWithRunway:
    """Chequing $6,500 and $1,500 of spending in each of July, August and September, so on 15
    October savings fall $774.19 by month end (16/31 of $1,500) and $1,500 in November:
    $4,225.81 when a term starts on 1 December."""

    @pytest.fixture
    def saver(self, on):
        where = banking.create_account(
            Actor.for_user(on),
            user=on,
            name="Everyday",
            type="chequing",
            opening_balance=Decimal("6500.00"),
            balance_date=date(2026, 10, 10),
        )
        groceries = Category.objects.get(user=on, name="Groceries")
        for day in (date(2026, 7, 1), date(2026, 8, 1), date(2026, 9, 1), date(2026, 10, 12)):
            transactions.create_transaction(
                Actor.for_user(on),
                account=where,
                merchant_name="Grocer",
                amount=Decimal("-1500.00" if day.month < 10 else "-10.00"),
                date=day,
                category=groceries,
            )
        return on

    def test_term_page_shows_savings_allowance_and_months(self, client, saver, today):
        term = make_term(saver, start="2026-12-01", end="2026-12-31")
        RecurringExpense.objects.create(
            user=saver, label="Rent", amount="800", start_date="2026-12-01", term=term
        )
        client.force_login(saver)
        page = client.get(reverse("term_detail", args=[term.pk])).content.decode()
        assert "Savings when it starts" in page and "$4,225.81" in page
        assert "$3,425.81" in page  # left at the end, no budgets
        # ($4,225.81 - $800) x 7 / 31 days
        assert "$773.57" in page and "Weekly allowance" in page
        assert "Rent <small>expense, linked</small>" in page


class TestTermPages:
    def test_create_from_the_school_template(self, client, on, today):
        client.force_login(on)
        page = client.get(reverse("term_create", args=["school"])).content.decode()
        assert "Add a school term" in page and "Tuition (CAD)" in page
        response = client.post(reverse("term_create", args=["school"]), school_template())
        term = Term.objects.get(user=on)
        assert response.status_code == 302 and response.url == term.get_absolute_url()
        assert term.incomeperiods.count() == 1 and term.recurringexpenses.count() == 2
        page = client.get(term.get_absolute_url()).content.decode()
        assert "Part-time pay, Winter 2027" in page and "Tuition, Winter 2027" in page
        assert "January 2027" in page and "April 2027" in page and "16.7 weeks" in page

    def test_coop_form_has_no_tuition(self, client, on):
        client.force_login(on)
        page = client.get(reverse("term_create", args=["coop"])).content.decode()
        assert "Add a co-op term" in page and "Tuition" not in page
        assert '<option value="gross" selected>' in page

    def test_create_refuses_bad_input(self, client, on):
        client.force_login(on)
        data = school_template(end_date="2026-01-01", rent="-5")
        page = client.post(reverse("term_create", args=["school"]), data).content.decode()
        assert "The last day can" in page and not Term.objects.exists()
        assert client.get(reverse("term_create", args=["summer"])).status_code == 404

    def test_edit_and_delete(self, client, on):
        term = make_term(on)
        item = IncomePeriod.objects.create(user=on, label="Job", amount="1", term=term)
        client.force_login(on)
        assert client.get(reverse("term_update", args=[term.pk])).status_code == 200
        response = client.post(
            reverse("term_update", args=[term.pk]),
            {
                "kind": "school",
                "name": "Winter term",
                "start_date": "2027-01-05",
                "end_date": "2027-04-24",
            },
        )
        assert response.status_code == 302
        term.refresh_from_db()
        assert term.name == "Winter term" and term.start_date == date(2027, 1, 5)
        assert (
            "Only the term goes"
            in client.get(reverse("term_delete", args=[term.pk])).content.decode()
        )
        response = client.post(reverse("term_delete", args=[term.pk]))
        assert response.url == reverse("terms") and not Term.objects.exists()
        item.refresh_from_db()
        assert item.term is None

    def test_detail_with_term_mode_off(self, client, alice):
        term = make_term(alice)
        client.force_login(alice)
        page = client.get(reverse("term_detail", args=[term.pk])).content.decode()
        assert "Term mode is off" in page


class TestItemLinks:
    def test_income_form_has_a_term_only_in_term_mode(self, client, alice):
        make_term(alice)
        client.force_login(alice)
        assert 'name="term"' not in client.get(reverse("income_create")).content.decode()
        set_term_mode(Actor.for_user(alice), True)
        page = client.get(reverse("income_create")).content.decode()
        assert 'name="term"' in page and "Winter 2027 (School, Jan 2027)" in page

    def test_add_from_a_term_page_links_and_returns_to_it(self, client, on):
        term = make_term(on)
        client.force_login(on)
        page = client.get(reverse("expense_create") + f"?term={term.pk}").content.decode()
        assert f'<option value="{term.pk}" selected>' in page
        response = client.post(
            reverse("expense_create"),
            {
                "label": "Books",
                "amount": "200",
                "frequency": "once",
                "start_date": "2027-01-10",
                "term": str(term.pk),
            },
        )
        assert response.url == term.get_absolute_url()
        assert RecurringExpense.objects.get(user=on).term == term

    def test_cannot_link_to_another_users_term(self, client, alice, bob):
        theirs = make_term(alice)
        set_term_mode(Actor.for_user(bob), True)
        client.force_login(bob)
        response = client.post(
            reverse("income_create"),
            {
                "label": "Bob's",
                "kind": "salary",
                "amount": "1",
                "basis": "net",
                "frequency": "monthly",
                "start_date": "2026-10-01",
                "term": str(theirs.pk),
            },
        )
        assert response.status_code == 200 and not IncomePeriod.objects.exists()

    def test_editing_with_term_mode_off_keeps_the_link(self, client, alice):
        term = make_term(alice)
        item = IncomePeriod.objects.create(user=alice, label="Job", amount="1", term=term)
        client.force_login(alice)
        client.post(
            reverse("income_update", args=[item.pk]),
            {
                "label": "Job",
                "kind": "salary",
                "amount": "2",
                "basis": "net",
                "frequency": "monthly",
                "start_date": "2026-10-01",
            },
        )
        item.refresh_from_db()
        assert item.amount == Decimal("2.00") and item.term == term

    def test_items_list_shows_terms_only_in_term_mode(self, client, alice):
        term = make_term(alice, name="Winter 2027")
        IncomePeriod.objects.create(user=alice, label="Job", amount="1", term=term)
        client.force_login(alice)
        assert term.get_absolute_url() not in client.get(reverse("plan_items")).content.decode()
        set_term_mode(Actor.for_user(alice), True)
        assert term.get_absolute_url() in client.get(reverse("plan_items")).content.decode()

    def test_turning_term_mode_off_changes_no_numbers(self, client, alice):
        term = make_term(alice, start="2026-10-01", end="2026-12-31")
        IncomePeriod.objects.create(
            user=alice, label="Job", amount="1000", start_date="2026-10-01", term=term
        )
        client.force_login(alice)
        url = reverse("plan") + "?month=2026-11"
        set_term_mode(Actor.for_user(alice), True)
        before = client.get(url).content.decode()
        set_term_mode(Actor.for_user(alice), False)
        after = client.get(url).content.decode()
        assert "$1,000.00" in before and "$1,000.00" in after

        # The page itself: the tab row above it and the palette after it gain or lose Terms.
        def page(html):
            return html.split('<header class="page-header"', 1)[1].split("</main>", 1)[0]

        assert page(before) == page(after)
