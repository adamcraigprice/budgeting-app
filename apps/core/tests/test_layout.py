"""The layout around every page: the five sections with the current one marked, a section's
tab row and its More menu, the account menu, Settings and the trail on its pages, the
signed-out header, and the theme cookie."""

import json
import re
from pathlib import Path

import pytest
from django.contrib.staticfiles import finders
from django.urls import reverse

from apps.core import navigation


@pytest.fixture
def signed_in(client, alice):
    client.force_login(alice)
    return client


def nav_of(html):
    return html.split('<nav class="site-nav"', 1)[1].split("</nav>", 1)[0]


def tabs_of(html):
    if '<nav class="section-tabs"' not in html:
        return ""
    return html.split('<nav class="section-tabs"', 1)[1].split("</nav>", 1)[0]


LINK = r'<a href="[^"]+"[^>]*>([^<]+)</a>'
CURRENT = r'<a href="[^"]+" aria-current="(page|true)">([^<]+)</a>'
# A sidebar item: its icon from the sprite, then its label.
ICON = (
    r'<svg class="icon" aria-hidden="true" focusable="false">'
    r'<use href="/static/vendor/icons\.svg#([a-z-]+)"></use></svg>'
)
ITEM = rf'<a href="[^"]+"[^>]*>{ICON}<span>([^<]+)</span></a>'
CURRENT_ITEM = rf'<a href="[^"]+" aria-current="(page|true)">{ICON}<span>([^<]+)</span></a>'


def trail_of(html):
    if '<nav class="settings-trail"' not in html:
        return ""
    return html.split('<nav class="settings-trail"', 1)[1].split("</nav>", 1)[0]


def account_menu_of(html):
    return html.split('<details class="account-menu', 1)[1].split("</details>", 1)[0]


def current_section(html):
    return [(state, label) for state, _, label in re.findall(CURRENT_ITEM, nav_of(html))]


def current_tab(html):
    return re.findall(CURRENT, tabs_of(html))


class TestCurrent:
    def test_own_url_is_the_page(self):
        assert navigation.current("/banking/", "/banking/") == "page"

    def test_deeper_url_is_among_its_pages(self):
        assert navigation.current("/budgets/123/edit/", "/budgets/") == "true"

    def test_prefix_wider_than_the_url(self):
        url, prefixes = "/banking/accounts/", ("/banking/",)
        assert navigation.current("/banking/balances/1/delete/", url, prefixes) == "true"
        assert navigation.current("/banking/accounts/", url, prefixes) == "page"

    def test_home_is_itself_only(self):
        assert navigation.current("/", "/") == "page"
        assert navigation.current("/banking/", "/") is None

    def test_other_pages_are_not_current(self):
        assert navigation.current("/budgets/", "/banking/") is None
        assert navigation.current("/budgets/", "/banking/accounts/", ("/banking/",)) is None


class TestLayoutFor:
    def test_five_sections_each_linking_to_its_first_tab(self):
        sections = navigation.layout_for("/")["sections"]
        assert [(s["label"], s["url"]) for s in sections] == [
            ("Home", "/"),
            ("Assistant", "/ai/chat/"),
            ("Spending", "/transactions/"),
            ("Plan", "/planning/"),
            ("Accounts", "/banking/accounts/"),
        ]

    def test_no_row_holds_more_than_four_tabs(self):
        flags = frozenset({"term_mode"})
        for section in navigation.NAV:
            url = navigation.reverse(section.tabs[0].url_name)
            detail = navigation.layout_for(url, flags)["section"]
            if not section.show_tabs:
                assert detail is None
                continue
            assert 1 <= len(detail["tabs"]) <= 4
            assert [t["label"] for t in detail["tabs"] + detail["more"]] == [
                tab.label for tab in section.tabs
            ]

    def test_home_has_no_tab_row(self):
        layout = navigation.layout_for("/")
        assert layout["section"] is None
        assert [s["current"] for s in layout["sections"]] == ["page", None, None, None, None]

    @pytest.mark.parametrize("path", ["/settings/", "/ai/", "/categories/", "/labels/", "/nope/"])
    def test_pages_outside_every_section(self, path):
        layout = navigation.layout_for(path)
        assert layout["section"] is None
        assert not any(s["current"] for s in layout["sections"])

    def test_settings_page_is_current_with_no_group(self):
        assert navigation.layout_for("/settings/")["settings"] == {
            "url": "/settings/",
            "current": "page",
            "group": None,
        }

    @pytest.mark.parametrize(
        "path,group,anchor",
        [
            ("/settings/fhsa/", "Preferences", "preferences"),
            ("/categories/", "Organize", "organize"),
            ("/categories/new/", "Organize", "organize"),
            ("/labels/", "Organize", "organize"),
            ("/imports/mappings/", "Organize", "organize"),
            ("/ai/", "Assistant", "assistant"),
            ("/ai/models/", "Assistant", "assistant"),
            ("/ai/keys/new/groq/", "Assistant", "assistant"),
            ("/accounts/2fa/", "Security", "security"),
            ("/accounts/2fa/totp/activate/", "Security", "security"),
            ("/accounts/password/change/", "Security", "security"),
            ("/privacy/", "Your data", "your-data"),
            ("/settings/data/", "Your data", "your-data"),
            ("/settings/changes/", "Your data", "your-data"),
        ],
    )
    def test_settings_groups_hold_their_pages(self, path, group, anchor):
        layout = navigation.layout_for(path)
        assert layout["settings"] == {
            "url": "/settings/",
            "current": "true",
            "group": {"label": group, "url": f"/settings/#{anchor}"},
        }
        assert layout["section"] is None
        assert not any(s["current"] for s in layout["sections"])

    @pytest.mark.parametrize(
        "path",
        ["/", "/ai/chat/", "/ai/activity/", "/imports/", "/imports/upload/", "/plaid/guide/"],
    )
    def test_section_pages_are_not_settings(self, path):
        layout = navigation.layout_for(path)
        assert layout["settings"] == {"url": "/settings/", "current": None, "group": None}
        assert any(s["current"] for s in layout["sections"])

    def test_every_group_has_a_heading_to_land_on(self):
        anchors = [group.anchor for group in navigation.SETTINGS]
        assert len(set(anchors)) == len(anchors) == 6

    def test_more_menu_names_the_current_tab(self):
        detail = navigation.layout_for("/planning/")["section"]
        assert (detail["more_label"], detail["more_current"]) == ("More", False)
        assert [t["label"] for t in detail["more"]] == ["Scenarios", "Trips", "Contribution room"]
        detail = navigation.layout_for("/planning/trips/new/")["section"]
        assert (detail["more_label"], detail["more_current"]) == ("Trips", True)
        assert not any(t["current"] for t in detail["tabs"])

    def test_sinking_funds_are_goals_and_funds_not_budgets(self):
        layout = navigation.layout_for("/budgets/funds/")
        assert [s["label"] for s in layout["sections"] if s["current"]] == ["Plan"]
        assert [(t["label"], t["current"]) for t in layout["section"]["tabs"] if t["current"]] == [
            ("Goals & funds", "true")
        ]


@pytest.mark.django_db
class TestSidebar:
    def test_sections_in_order(self, signed_in):
        html = nav_of(signed_in.get(reverse("home")).content.decode())
        assert re.findall(ITEM, html) == [
            ("house", "Home"),
            ("sparkles", "Assistant"),
            ("receipt", "Spending"),
            ("target", "Plan"),
            ("landmark", "Accounts"),
        ]
        assert "nav-heading" not in html

    def test_home_marks_home_and_has_no_tabs(self, signed_in):
        html = signed_in.get(reverse("home")).content.decode()
        assert current_section(html) == [("page", "Home")]
        assert tabs_of(html) == ""

    def test_tab_rows(self, signed_in):
        def row(url_name):
            return re.findall(LINK, tabs_of(signed_in.get(reverse(url_name)).content.decode()))

        assert row("ai_chat") == ["Chat", "Proposals", "Suggestions", "Activity"]
        assert row("transaction_list") == ["Transactions", "Budgets", "Insights", "Trends"]
        assert row("plan") == [
            "Monthly plan",
            "Goals &amp; funds",
            "Bills",
            "Runway",
            "Scenarios",
            "Trips",
            "Contribution room",
        ]
        assert row("account_list") == [
            "Accounts",
            "Net worth",
            "Import",
            "Bank connections",
            "Returns",
        ]

    def test_more_menu(self, signed_in):
        html = tabs_of(signed_in.get(reverse("plan")).content.decode())
        row, menu = html.split('<details class="tab-more"', 1)
        assert re.findall(LINK, row)[-1] == "Runway"
        assert "<summary>More</summary>" in menu
        assert re.findall(LINK, menu) == ["Scenarios", "Trips", "Contribution room"]
        html = tabs_of(signed_in.get(reverse("scenarios")).content.decode())
        assert '<details class="tab-more is-current"' in html
        assert "<summary>Scenarios</summary>" in html
        assert re.findall(CURRENT, html) == [("page", "Scenarios")]
        assert "tab-more" not in tabs_of(signed_in.get(reverse("budget_list")).content.decode())

    def test_terms_only_with_term_mode(self, signed_in, alice):
        from apps.core.audit import Actor
        from apps.planning.models import Term
        from apps.users.services import set_term_mode

        def labels():
            return re.findall(LINK, tabs_of(signed_in.get(reverse("plan")).content.decode()))

        assert "Terms" not in labels()
        set_term_mode(Actor.for_user(alice), True)
        assert labels()[4:] == ["Scenarios", "Trips", "Terms", "Contribution room"]
        html = signed_in.get(reverse("terms")).content.decode()
        assert current_tab(html) == [("page", "Terms")]
        assert current_section(html) == [("true", "Plan")]
        term = Term.objects.create(
            user=alice, kind="coop", name="W27", start_date="2027-01-04", end_date="2027-04-30"
        )
        html = signed_in.get(reverse("term_detail", args=[term.pk])).content.decode()
        assert current_tab(html) == [("true", "Terms")]

    @pytest.mark.parametrize(
        "url_name,section,section_state,tab,tab_state",
        [
            ("ai_chat", "Assistant", "page", "Chat", "page"),
            ("ai_proposals", "Assistant", "true", "Proposals", "page"),
            ("ai_suggestions", "Assistant", "true", "Suggestions", "page"),
            ("ai_activity", "Assistant", "true", "Activity", "page"),
            ("transaction_list", "Spending", "page", "Transactions", "page"),
            ("one_off_list", "Spending", "true", "Transactions", "true"),
            ("budget_create", "Spending", "true", "Budgets", "true"),
            ("insights", "Spending", "true", "Insights", "page"),
            ("trends", "Spending", "true", "Trends", "page"),
            ("plan", "Plan", "page", "Monthly plan", "page"),
            ("net_pay", "Plan", "true", "Monthly plan", "true"),
            ("goal_list", "Plan", "true", "Goals &amp; funds", "page"),
            ("fund_list", "Plan", "true", "Goals &amp; funds", "true"),
            ("fund_create", "Plan", "true", "Goals &amp; funds", "true"),
            ("recurring", "Plan", "true", "Bills", "page"),
            ("runway", "Plan", "true", "Runway", "page"),
            ("trip_list", "Plan", "true", "Trips", "page"),
            ("contribution_room", "Plan", "true", "Contribution room", "page"),
            ("account_list", "Accounts", "page", "Accounts", "page"),
            ("account_create", "Accounts", "true", "Accounts", "true"),
            ("net_worth", "Accounts", "true", "Net worth", "page"),
            ("import_upload", "Accounts", "true", "Import", "true"),
            ("plaid_connections", "Accounts", "true", "Bank connections", "page"),
        ],
    )
    def test_section_and_tab_are_marked(
        self, signed_in, url_name, section, section_state, tab, tab_state
    ):
        html = signed_in.get(reverse(url_name)).content.decode()
        assert current_section(html) == [(section_state, section)]
        assert current_tab(html) == [(tab_state, tab)]

    @pytest.mark.parametrize(
        "url_name,group",
        [
            ("fhsa_settings", "Preferences"),
            ("category_list", "Organize"),
            ("category_create", "Organize"),
            ("label_list", "Organize"),
            ("column_mapping_list", "Organize"),
            ("ai_settings", "Assistant"),
            ("mfa_index", "Security"),
            ("account_change_password", "Security"),
            ("privacy", "Your data"),
            ("your_data", "Your data"),
            ("audit_log", "Your data"),
        ],
    )
    def test_settings_pages_show_settings_and_their_group(self, signed_in, url_name, group):
        html = signed_in.get(reverse(url_name)).content.decode()
        assert current_section(html) == [] and tabs_of(html) == ""
        assert re.findall(LINK, trail_of(html)) == ["Settings", group]
        anchor = next(g.anchor for g in navigation.SETTINGS if g.label == group)
        assert f'href="/settings/#{anchor}"' in trail_of(html)
        assert '<a href="/settings/" aria-current="true">Settings</a>' in account_menu_of(html)
        assert '<details class="account-menu is-current"' in html

    def test_settings_page_is_marked_in_the_account_menu(self, signed_in):
        html = signed_in.get(reverse("settings")).content.decode()
        assert current_section(html) == [] and tabs_of(html) == "" and trail_of(html) == ""
        assert '<a href="/settings/" aria-current="page">Settings</a>' in account_menu_of(html)

    @pytest.mark.parametrize("url_name", ["home", "ai_activity", "import_list", "plaid_guide"])
    def test_section_pages_have_no_settings_trail(self, signed_in, url_name):
        html = signed_in.get(reverse(url_name)).content.decode()
        assert trail_of(html) == "" and '<details class="account-menu"' in html
        assert '<a href="/settings/">Settings</a>' in account_menu_of(html)

    def test_signed_out_privacy_note_has_no_trail(self, client):
        html = client.get(reverse("privacy")).content.decode()
        assert trail_of(html) == "" and "account-menu" not in html

    def test_settings_groups(self, signed_in):
        html = signed_in.get(reverse("settings")).content.decode()
        main = html.split('<main id="main"', 1)[1].split("</main>", 1)[0]
        assert re.findall(r"<h2 id=\"([a-z-]+)\">([^<]+)</h2>", main) == [
            (group.anchor, group.label) for group in navigation.SETTINGS
        ]
        groups = dict(
            zip(
                [group.label for group in navigation.SETTINGS],
                main.split('<section class="card"')[1:],
                strict=True,
            )
        )
        expected = {
            "Preferences": ["fhsa_settings", "contribution_room"],
            "Organize": ["category_list", "label_list", "column_mapping_list"],
            "Assistant": ["ai_settings", "ai_activity"],
            "Security": ["mfa_index", "account_change_password"],
            "Your data": ["privacy", "your_data", "audit_log"],
            "Getting started": ["home", "ai_setup", "plaid_guide"],
        }
        for label, names in expected.items():
            links = [
                href.split("#")[0] for href in re.findall(r'<a [^>]*href="([^"]+)"', groups[label])
            ]
            assert links == [reverse(name) for name in names], label
        assert f'action="{reverse("set_theme")}"' in groups["Preferences"]
        assert f'action="{reverse("term_mode_toggle")}"' in groups["Preferences"]
        assert "dashboard" not in main.lower() and "under Planning" not in main

    def test_settings_says_whether_ai_and_term_mode_are_on(self, signed_in, alice):
        from apps.ai.models import AISettings
        from apps.core.audit import Actor
        from apps.users.services import set_term_mode

        def badges():
            main = signed_in.get(reverse("settings")).content.decode().split('<main id="main"')[1]
            return re.findall(r'<span class="badge[^"]*">([^<]+)</span>', main)

        assert badges() == ["Off", "Off"]
        set_term_mode(Actor.for_user(alice), True)
        AISettings.objects.update_or_create(user=alice, defaults={"enabled": True})
        assert badges() == ["On", "On"]

    def test_account_menu_is_settings_and_sign_out(self, signed_in, alice):
        html = signed_in.get(reverse("home")).content.decode()
        menu = html.split('<details class="account-menu"', 1)[1].split("</details>", 1)[0]
        assert alice.email in menu
        assert re.findall(r'href="([^"]+)"', menu) == [reverse("settings")]
        assert re.findall(r'action="([^"]+)"', menu) == [reverse("account_logout")]

    def test_settings_reaches_what_left_the_menus(self, signed_in):
        html = signed_in.get(reverse("settings")).content.decode()
        main = html.split('<main id="main"', 1)[1]
        for name in (
            "ai_settings",
            "mfa_index",
            "account_change_password",
            "category_list",
            "label_list",
            "column_mapping_list",
        ):
            assert f'href="{reverse(name)}"' in main
        assert f'action="{reverse("set_theme")}"' in main

    def test_goals_and_funds_switch(self, signed_in):
        goals = signed_in.get(reverse("goal_list")).content.decode()
        funds = signed_in.get(reverse("fund_list")).content.decode()
        switch = '<nav class="segmented" aria-label="Goals or sinking funds">'
        on_goals = goals.split(switch, 1)[1].split("</nav>", 1)[0]
        on_funds = funds.split(switch, 1)[1].split("</nav>", 1)[0]
        assert '<strong aria-current="page">Goals</strong>' in on_goals
        assert f'<a href="{reverse("fund_list")}">Sinking funds</a>' in on_goals
        assert '<strong aria-current="page">Sinking funds</strong>' in on_funds
        assert f'<a href="{reverse("goal_list")}">Goals</a>' in on_funds

    def test_stylesheet_skip_link_and_menu_script(self, signed_in):
        html = signed_in.get(reverse("plan")).content.decode()
        assert 'href="/static/css/app.css"' in html
        assert 'src="/static/js/layout.js"' in html
        assert '<a class="skip-link" href="#main">' in html and 'id="main"' in html
        assert html.count('x-data="menu"') == 2 and "menu-toggle" not in html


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
        html = signed_in.get(reverse("settings")).content.decode()
        assert f'<html lang="en" data-theme="{theme}">' in html
        assert f'value="{theme}" aria-pressed="true"' in html

    def test_system_clears_the_cookie(self, signed_in):
        self.post(signed_in, "dark")
        response = self.post(signed_in, "system")
        assert response.cookies[navigation.THEME_COOKIE].value == ""
        html = signed_in.get(reverse("settings")).content.decode()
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


def header_of(html):
    """The page's own header (`<header class="page-header">`), or "" when it has none."""
    main = html.split('<main id="main"', 1)[1]
    found = re.search(r'<header class="page-header[^"]*">(.*?)</header>', main, re.S)
    return found.group(1) if found else ""


TAB_PAGES = [tab.url_name for section in navigation.NAV for tab in section.tabs]
# Pages below a tab's own page, each pointing back up with a crumb.
SUB_PAGES = [
    "account_create",
    "transaction_create",
    "one_off_list",
    "budget_create",
    "goal_create",
    "fund_create",
    "plan_items",
    "net_pay",
    "income_create",
    "expense_create",
    "trip_create",
    "room_create",
    "import_upload",
    "category_create",
    "ai_setup",
]


@pytest.mark.django_db
class TestPageHeaders:
    """The one header pattern: the title as h1, at most one primary action, no crumb on a
    tab's own page and no links that only repeat the section's tab row."""

    @pytest.mark.parametrize("url_name", TAB_PAGES)
    def test_a_tab_page_has_one_title_one_primary_action_and_no_crumb(self, signed_in, url_name):
        html = signed_in.get(reverse(url_name)).content.decode()
        header = header_of(html)
        assert header.count("<h1") == 1, url_name
        assert header.count("button primary") <= 1, url_name
        assert 'class="crumb"' not in header, url_name

    @pytest.mark.parametrize("url_name", TAB_PAGES)
    def test_a_tab_page_header_doesnt_repeat_the_tab_row(self, signed_in, url_name):
        html = signed_in.get(reverse(url_name)).content.decode()
        siblings = set(re.findall(r'href="([^"?#]+)"', tabs_of(html))) - {reverse(url_name)}
        linked = set(re.findall(r'href="([^"?#]+)"', header_of(html)))
        assert not linked & siblings, (url_name, linked & siblings)

    @pytest.mark.parametrize("url_name", SUB_PAGES)
    def test_a_page_below_a_tab_has_a_crumb_back(self, signed_in, url_name):
        header = header_of(signed_in.get(reverse(url_name)).content.decode())
        assert re.search(r'<p class="crumb"><a href="[^"]+">← ', header), url_name
        assert header.count("button primary") <= 1, url_name

    def test_goals_and_funds_rely_on_their_switch(self, signed_in):
        for name, other in (("goal_list", "fund_list"), ("fund_list", "goal_list")):
            header = header_of(signed_in.get(reverse(name)).content.decode())
            assert reverse(other) not in header, name

    def test_bills_is_a_tab_not_a_page_under_the_plan(self, signed_in):
        header = header_of(signed_in.get(reverse("recurring")).content.decode())
        assert "← Monthly plan" not in header and "<h1>Bills</h1>" in header


@pytest.mark.django_db
def test_app_is_branded_copia(signed_in, client):
    html = signed_in.get(reverse("home")).content.decode()
    assert '<a class="brand" href="/">Copia</a>' in html
    assert re.search(r"<title>[^<]*· Copia</title>", html)
    client.logout()
    signed_out = client.get(reverse("account_login")).content.decode()
    assert ">Copia</a>" in signed_out and ">Budget</a>" not in signed_out


def test_names_shown_outside_the_app_say_copia(settings):
    from apps.plaid_sync import client as plaid_client

    assert plaid_client.CLIENT_NAME == "Copia"
    assert settings.MFA_TOTP_ISSUER == "Copia"


class TestPalette:
    """Search or ask (templates/core/partials/palette.html); static/js/palette.js runs it."""

    def test_lists_every_page_and_the_things_to_add(self, client, alice):
        client.force_login(alice)
        html = client.get(reverse("account_list")).content.decode()
        palette = html.split('<dialog id="palette"', 1)[1].split("</dialog>", 1)[0]
        for section in navigation.NAV:
            for tab in section.tabs:
                shown = not tab.flag  # term mode is off
                assert (f'href="{reverse(tab.url_name)}"' in palette) is shown, tab.label
        for url_name in ("import_upload", "transaction_create", "category_list", "settings"):
            assert f'href="{reverse(url_name)}"' in palette
        # Its button waits for the script, so it's never one that does nothing.
        button = html.split("data-palette-open", 1)[1].split(">", 1)[0]
        assert button.endswith("hidden")

    def test_a_flagged_page_is_listed_when_its_flag_is_on(self):
        terms = reverse("terms")
        assert terms not in [c["url"] for c in navigation.commands()]
        assert terms in [c["url"] for c in navigation.commands(frozenset({"term_mode"}))]

    def test_finds_what_people_type(self):
        """static/js/palette.js puts a page before a form that adds one ("rent" is Bills)."""
        rows = {c["label"]: c for c in navigation.commands()}
        assert "rent" in rows["Bills"]["words"] and not rows["Bills"]["adds"]
        assert "rent" in rows["Add a recurring expense"]["words"]
        assert rows["Add a recurring expense"]["adds"]
        assert "undo import" in rows["Import"]["words"]
        assert "delete transaction" in rows["Transactions"]["words"]

    def test_sign_out_is_one_press(self, client, alice):
        client.force_login(alice)
        html = client.get(reverse("home")).content.decode()
        assert f'<a href="{reverse("account_logout")}" data-palette-sign-out>' in html
        assert html.count("data-palette-sign-out") == 1

    def test_words_name_real_pages(self):
        tabs = {tab.url_name for section in navigation.NAV for tab in section.tabs}
        assert set(navigation.PAGE_WORDS) <= tabs

    def test_offers_to_ask_only_with_ai_on(self, client, alice):
        from apps.ai.tests.conftest import make_key, make_settings

        client.force_login(alice)
        assert "data-palette-ask" not in client.get(reverse("home")).content.decode()
        make_key(alice)
        make_settings(alice, enabled=True)
        # On the chat page too, which has no panel.
        for name in ("home", "ai_chat"):
            assert "data-palette-ask" in client.get(reverse(name)).content.decode()

    def test_not_for_signed_out_pages(self, client, db):
        html = client.get(reverse("account_login")).content.decode()
        assert "palette" not in html


def test_back_closes_what_covers_the_page_on_a_phone(signed_in):
    """The assistant and the search box fill a phone's screen: Back closes them (back.js), which
    has to be there before the two scripts that call it."""
    page = signed_in.get(reverse("home")).content.decode()
    assert page.index("js/back.js") < page.index("js/palette.js")
    for script in ("palette.js", "dock.js"):
        code = Path(finders.find(f"js/{script}")).read_text()
        assert "copiaCover(" in code and "copiaUncover(" in code


def test_htmx_keeps_no_copy_of_a_page_on_the_device(signed_in):
    """htmx puts the page in sessionStorage before it changes the URL (a chat's first answer)
    unless it's told not to; pages are `no-store`."""
    page = signed_in.get(reverse("home")).content.decode()
    config = json.loads(re.search(r"name=\"htmx-config\" content='([^']+)'", page)[1])
    assert config["historyCacheSize"] == 0 and config["refreshOnHistoryMiss"] is True
