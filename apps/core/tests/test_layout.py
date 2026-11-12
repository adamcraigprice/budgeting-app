"""The layout around every page: grouped navigation with the current section marked, the
account menu, the signed-out header, and the theme cookie."""

import re

import pytest
from django.urls import reverse

from apps.core import navigation


@pytest.fixture
def signed_in(client, alice):
    client.force_login(alice)
    return client


def nav_of(html):
    return html.split('<nav class="site-nav"', 1)[1].split("</nav>", 1)[0]


def current_links(html):
    return re.findall(r'<a href="([^"]+)" aria-current="(page|true)">([^<]+)</a>', nav_of(html))


class TestCurrent:
    def test_own_url_is_the_page(self):
        assert navigation.current("/banking/", "/banking/") == "page"

    def test_deeper_url_is_in_the_section(self):
        assert navigation.current("/budgets/123/edit/", "/budgets/") == "true"

    def test_section_prefix_wider_than_the_url(self):
        assert navigation.current("/banking/balances/1/delete/", "/banking/accounts/", "/banking/")
        assert navigation.current("/banking/accounts/", "/banking/accounts/", "/banking/") == "page"

    def test_home_is_its_own_section_only(self):
        assert navigation.current("/", "/") == "page"
        assert navigation.current("/banking/", "/") is None

    def test_other_sections_are_not_current(self):
        assert navigation.current("/budgets/", "/banking/") is None
        assert navigation.current("/budgets/", "/banking/accounts/", "/banking/") is None


def test_every_nav_item_resolves():
    for group in navigation.groups_for("/"):
        assert group["items"]
        for item in group["items"]:
            assert item["url"].startswith("/")


@pytest.mark.django_db
class TestSidebar:
    def test_groups_in_order(self, signed_in):
        html = nav_of(signed_in.get(reverse("home")).content.decode())
        headings = re.findall(r'<p class="nav-heading"[^>]*>([^<]+)</p>', html)
        assert headings == ["Overview", "Money", "Planning"]
        labels = re.findall(r'<a href="[^"]+"[^>]*>([^<]+)</a>', html)
        assert labels == [
            "Dashboard",
            "Insights",
            "Trends",
            "Net worth",
            "Ask AI",
            "Accounts",
            "Transactions",
            "Import",
            "Bank connections",
            "Monthly plan",
            "Runway",
            "Scenarios",
            "Trips",
            "Recurring &amp; subscriptions",
            "Budgets",
            "Sinking funds",
            "Goals",
            "Contribution room",
            "Categories",
            "Labels",
        ]

    def test_terms_only_with_term_mode(self, signed_in, alice):
        from apps.core.audit import Actor
        from apps.planning.models import Term
        from apps.users.services import set_term_mode

        def labels():
            html = nav_of(signed_in.get(reverse("plan")).content.decode())
            return re.findall(r'<a href="[^"]+"[^>]*>([^<]+)</a>', html)

        assert "Terms" not in labels()
        set_term_mode(Actor.for_user(alice), True)
        planning = labels()[9:]
        assert planning[:6] == [
            "Monthly plan",
            "Runway",
            "Terms",
            "Scenarios",
            "Trips",
            "Recurring &amp; subscriptions",
        ]
        html = signed_in.get(reverse("terms")).content.decode()
        assert [(s, text) for _, s, text in current_links(html)] == [("page", "Terms")]
        term = Term.objects.create(
            user=alice, kind="coop", name="W27", start_date="2027-01-04", end_date="2027-04-30"
        )
        html = signed_in.get(reverse("term_detail", args=[term.pk])).content.decode()
        assert [(s, text) for _, s, text in current_links(html)] == [("true", "Terms")]

    def test_home_marks_dashboard(self, signed_in):
        html = signed_in.get(reverse("home")).content.decode()
        assert current_links(html) == [("/", "page", "Dashboard")]

    @pytest.mark.parametrize(
        "url_name,label,state",
        [
            ("account_list", "Accounts", "page"),
            ("account_create", "Accounts", "true"),
            ("transaction_list", "Transactions", "page"),
            ("import_upload", "Import", "true"),
            ("column_mapping_list", "Import", "true"),
            ("budget_create", "Budgets", "true"),
            ("category_list", "Categories", "page"),
            ("label_list", "Labels", "page"),
            ("plan", "Monthly plan", "page"),
            ("net_pay", "Monthly plan", "true"),
            ("runway", "Runway", "page"),
        ],
    )
    def test_section_is_marked(self, signed_in, url_name, label, state):
        html = signed_in.get(reverse(url_name)).content.decode()
        assert [(s, text) for _, s, text in current_links(html)] == [(state, label)]

    def test_account_menu(self, signed_in, alice):
        html = signed_in.get(reverse("home")).content.decode()
        menu = html.split('<details class="account-menu">', 1)[1].split("</details>", 1)[0]
        assert alice.email in menu
        assert reverse("mfa_index") in menu and reverse("account_change_password") in menu
        assert f'href="{reverse("settings")}"' in menu
        assert f'action="{reverse("account_logout")}"' in menu
        assert f'action="{reverse("set_theme")}"' in menu

    def test_stylesheet_skip_link_and_menu_script(self, signed_in):
        html = signed_in.get(reverse("home")).content.decode()
        assert 'href="/static/css/app.css"' in html
        assert 'src="/static/js/layout.js"' in html
        assert '<a class="skip-link" href="#main">' in html and 'id="main"' in html
        assert 'x-data="navMenu"' in html and 'aria-controls="sidebar-body"' in html


@pytest.mark.django_db
class TestSignedOut:
    def test_login_page_has_no_sidebar(self, client):
        html = client.get(reverse("account_login")).content.decode()
        assert 'class="site-nav"' not in html and "account-menu" not in html
        assert 'class="topbar"' in html and 'href="/static/css/app.css"' in html
        assert 'class="page entrance"' in html

    def test_login_button_is_the_primary_action(self, client):
        html = client.get(reverse("account_login")).content.decode()
        assert re.search(r'<button\s+type="submit"\s+class="\s*primary">', html)


@pytest.mark.django_db
class TestTheme:
    def post(self, client, theme, next_url="/budgets/"):
        return client.post(reverse("set_theme"), {"theme": theme, "next": next_url})

    @pytest.mark.parametrize("theme", ["light", "dark"])
    def test_saves_the_theme_and_goes_back(self, signed_in, theme):
        response = self.post(signed_in, theme)
        assert response.status_code == 302 and response["Location"] == "/budgets/"
        cookie = response.cookies[navigation.THEME_COOKIE]
        assert cookie.value == theme and cookie["httponly"] and cookie["samesite"] == "Lax"
        html = signed_in.get(reverse("home")).content.decode()
        assert f'<html lang="en" data-theme="{theme}">' in html
        assert f'value="{theme}" aria-pressed="true"' in html

    def test_system_clears_the_cookie(self, signed_in):
        self.post(signed_in, "dark")
        response = self.post(signed_in, "system")
        assert response.cookies[navigation.THEME_COOKIE].value == ""
        html = signed_in.get(reverse("home")).content.decode()
        assert "data-theme" not in html.split(">", 2)[1]
        assert 'value="system" aria-pressed="true"' in html

    def test_unknown_theme_is_refused(self, signed_in):
        assert self.post(signed_in, "neon").status_code == 400

    def test_unknown_cookie_value_follows_the_device(self, signed_in):
        signed_in.cookies[navigation.THEME_COOKIE] = '"><script>'
        html = signed_in.get(reverse("home")).content.decode()
        assert '<html lang="en">' in html

    @pytest.mark.parametrize("next_url", ["https://evil.example/", "//evil.example/", ""])
    def test_never_redirects_off_site(self, signed_in, next_url):
        response = self.post(signed_in, "dark", next_url)
        assert response["Location"] == reverse("home")

    def test_post_only(self, signed_in):
        assert signed_in.get(reverse("set_theme")).status_code == 405

    def test_needs_a_login(self, client):
        response = self.post(client, "dark")
        assert response.status_code == 302 and "/accounts/login/" in response["Location"]
