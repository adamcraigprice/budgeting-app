"""The scripts every page runs (forms.js, back.js), pressed in a real Chromium against the app: what
the other tests can only read. Skipped where Playwright or its Chromium isn't installed."""

import sys
from pathlib import Path

import pytest
from allauth.account.models import EmailAddress
from allauth.mfa.totp.internal.auth import TOTP, generate_totp_secret
from django.urls import reverse

from apps.ai.tests.conftest import make_key, make_settings
from apps.banking.models import Account
from apps.transactions.models import Category, Transaction

sync_api = pytest.importorskip("playwright.sync_api")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts" / "showcase"))

import capture  # noqa: E402

# What iOS 15 and Chrome 102 don't have.
NO_TIMEOUT = "delete AbortSignal.timeout;"
NO_REQUEST_SUBMIT = "delete HTMLFormElement.prototype.requestSubmit;"
PHONE = {"viewport": {"width": 390, "height": 844}, "has_touch": True, "is_mobile": True}


@pytest.fixture(scope="module")
def chromium():
    with pytest.MonkeyPatch.context() as patch, sync_api.sync_playwright() as playwright:
        # Playwright keeps an event loop in this thread, where the tests read the database.
        patch.setenv("DJANGO_ALLOW_ASYNC_UNSAFE", "true")
        path = capture.chromium_path() or playwright.chromium.executable_path
        if not Path(path).exists():
            pytest.skip("Playwright has no Chromium here")
        browser = playwright.chromium.launch(executable_path=path)
        yield browser
        browser.close()


@pytest.fixture
def open_page(chromium, live_server, client):
    """open_page(user, script, **context) is a page of its own, signed in as `user` when there
    is one, with `script` run before the app's own. `page.posts` lists every POST it sends."""
    contexts = []

    def make(user=None, script="", **options):
        context = chromium.new_context(base_url=live_server.url, **options)
        context.set_default_timeout(5_000)
        contexts.append(context)
        if user:
            client.force_login(user)
            session = client.cookies["sessionid"].value
            context.add_cookies([{"name": "sessionid", "value": session, "url": live_server.url}])
        if script:
            context.add_init_script(script)
        page = context.new_page()
        page.posts, page.failures = [], []
        page.on("request", lambda r: page.posts.append(r.url) if r.method == "POST" else None)
        page.on("pageerror", lambda error: page.failures.append(str(error)))
        return page

    yield make
    for context in contexts:
        context.close()


@pytest.fixture
def chequing(alice):
    return Account.objects.create(user=alice, name="Everyday", type="chequing")


def stop(route):
    """What the browser's Stop does to a page change: the page stays as it is."""
    route.abort("aborted")


def fill_in_purchase(page):
    page.goto(reverse("transaction_create"))
    page.fill("[name=merchant_name]", "Loblaws")
    page.fill("[name=amount]", "12.50")


# --- Older browsers ---


@pytest.mark.parametrize(
    "missing",
    [NO_TIMEOUT, NO_REQUEST_SUBMIT, NO_TIMEOUT + NO_REQUEST_SUBMIT],
    ids=["no timeout", "no requestSubmit", "neither"],
)
class TestOlderPhone:
    """Every form with typed text said "Copia didn't answer", sign-in included (ISSUE-921)."""

    def test_sign_in_and_add_a_purchase(self, open_page, alice, chequing, missing):
        EmailAddress.objects.create(user=alice, email=alice.email, verified=True, primary=True)
        page = open_page(script=missing, **PHONE)
        page.goto(reverse("account_login"))
        page.fill("main [name=login]", alice.email)
        page.fill("main [name=password]", "x-password-123")
        page.tap("main form button[type=submit]")
        page.locator(".account-menu").wait_for()
        assert len(page.posts) == 1

        fill_in_purchase(page)
        page.tap("main form button[type=submit]")
        page.wait_for_url(lambda url: reverse("transaction_create") not in url)
        assert len(page.posts) == 2 and page.failures == []
        assert Transaction.objects.for_user(alice).get().merchant_name == "Loblaws"

    def test_a_category_picked_on_a_row(self, open_page, alice, chequing, missing):
        row = Transaction.objects.create(
            user=alice, account=chequing, date="2026-10-14", amount="-4.00", merchant_name="Bao"
        )
        dining = Category.objects.get(user=alice, name="Dining")
        page = open_page(alice, missing, **PHONE)
        page.goto(reverse("transaction_list") + "?view=all")
        with page.expect_response(lambda r: r.request.method == "POST"):
            page.select_option("select[name=category]:visible", str(dining.pk))
        row.refresh_from_db()
        assert row.category == dining
        assert len(page.posts) == 1 and page.failures == []

    def test_a_question_and_the_search_box(self, open_page, alice, missing):
        """Scripts that press a form's button for you: the chat's Enter, the box's Sign out."""
        make_key(alice)
        make_settings(alice, enabled=True)
        page = open_page(alice, missing)
        page.goto(reverse("ai_chat"))
        page.route("**/ai/**", lambda route: route.abort())  # it only has to be asked
        page.fill("#chat-message", "How much did I spend?")
        page.keyboard.press("Enter")
        page.get_by_text("Your question is still here").wait_for()
        assert len(page.posts) == 1

        page.goto(reverse("home"))
        page.keyboard.press("Control+k")
        page.fill("#palette-input", "sign out")
        page.keyboard.press("Enter")
        page.locator(".app.signed-out").wait_for()
        assert len(page.posts) == 2 and page.failures == []


def test_no_search_box_before_there_were_dialogs(open_page, alice):
    """iOS 15.0 to 15.3 would show the box, and the one for a dropped file, as text on the page."""
    page = open_page(alice, "delete HTMLDialogElement.prototype.showModal;")
    page.goto(reverse("home"))
    assert page.locator("dialog").count() == 0
    assert not page.locator("[data-palette-open]").first.is_visible()
    page.keyboard.press("Control+k")
    assert page.failures == []


# --- One press, one form (forms.js) ---


def test_a_button_outside_its_form_stops_waiting_too(open_page, alice):
    """Cancel while signing in with a code belongs to a form further down the page (ISSUE-924)."""
    EmailAddress.objects.create(user=alice, email=alice.email, verified=True, primary=True)
    TOTP.activate(alice, generate_totp_secret())
    page = open_page()
    page.clock.install()
    page.goto(reverse("account_login"))
    page.fill("main [name=login]", alice.email)
    page.fill("main [name=password]", "x-password-123")
    page.click("main form button[type=submit]")
    page.wait_for_url(f"**{reverse('mfa_authenticate')}")
    page.route(f"**{reverse('account_logout')}", stop)
    cancel = page.get_by_role("button", name="Cancel")
    cancel.click()
    sync_api.expect(cancel).to_have_attribute("aria-busy", "true")
    page.clock.fast_forward(21_000)
    sync_api.expect(cancel).not_to_have_attribute("aria-busy", "true")


# --- The search box and Back on a phone (back.js) ---


def test_a_question_from_the_search_box_arrives_on_a_phone(open_page, alice):
    """Closing the box takes its step out of the history, which stopped the page change to the
    chat when the answer took a moment (ISSUE-923). Setup's own chat takes no questions."""
    make_key(alice)
    make_settings(alice, enabled=True)
    page = open_page(alice, **PHONE)
    page.goto(reverse("ai_setup"))
    held = []
    page.route("**/chat/?ask=*", lambda route: held.append(route))
    page.locator("[data-palette-open]:visible").first.tap()
    page.fill("#palette-input", "How much did I spend on food?")
    page.locator("[data-palette-ask]").tap()
    page.wait_for_timeout(400)
    held[0].continue_()
    page.wait_for_url("**/chat/?ask=*")
    assert page.input_value("#chat-message") == "How much did I spend on food?"
    # Back shows the page it was asked on, with nothing over it, and needs one press only.
    page.go_back()
    page.wait_for_url(f"**{reverse('ai_setup')}")
    page.wait_for_function("!history.state?.covered")
    assert not page.locator("dialog[open]").count()
