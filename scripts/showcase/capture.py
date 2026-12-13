"""Showcase screenshots: signs in the demo user on the local dev server with Playwright (real
Chromium), saves each feature page at deviceScaleFactor 2 (light and dark where it helps), and
writes manifest.json and manifest.md next to the images. Every page's text and HTML go through
privacy.check_page first; a hit refuses the save and the run fails.

DEBUG only, on the made-up demo account (manage.py seed_demo). Run it from the repo root:

    .venv/bin/python scripts/showcase/capture.py --prepare --reset  # fresh demo, keys, AI on
    .venv/bin/python scripts/showcase/capture.py                  # every shot
    .venv/bin/python scripts/showcase/capture.py --only budgets   # some shots (names or slugs)

--prepare (optionally with --reset, which recreates the demo user first) stores the DEBUG dev
keys from the environment on demo@example.com through seed_dev_credentials and turns AI on. The
AI shots ask the real provider (Cloudflare, then Groq) and wait for its rate limits. The Plaid
shots link Plaid Sandbox's test bank, which adds its accounts to the demo, so they run last and
the next run needs `--prepare --reset` (other shots are refused while a bank is linked).
"""

import argparse
import datetime
import glob
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))

import manifest  # noqa: E402
import privacy  # noqa: E402
from manifest import Shot  # noqa: E402

DEMO_PASSWORD = "copia-demo-2026"
VIEWPORT = {"width": 1440, "height": 900}
SCALE = 2
AI_TIMEOUT_MS = 240_000

CHAT_QUESTION = "Where did most of my money go last month, apart from rent?"
PROPOSAL_REQUEST = (
    "I got a co-op job at Northwind Labs starting January 4, paying $2,150 before tax every "
    "two weeks until the end of April. Can you add it to my plan?"
)


# Screenshots want charts fully drawn, not mid-animation: Chart.js's animation is turned off as
# soon as its script defines window.Chart. Only the capture's browser runs this.
NO_CHART_ANIMATION = """
(() => {
  let chart;
  Object.defineProperty(window, "Chart", {
    configurable: true,
    get: () => chart,
    set: (value) => {
      chart = value;
      if (value && value.defaults) value.defaults.animation = false;
    },
  });
})();
"""


class PrivacyError(RuntimeError):
    pass


def previous_month(today):
    first = today.replace(day=1)
    return (first - datetime.timedelta(days=1)).strftime("%Y-%m")


def static_shots(today):
    """The feature pages, in showcase order. `{prev}` is last month (YYYY-MM): early in a month
    the current month's charts are mostly rent, so month-level charts show the month before."""
    prev = previous_month(today)
    shots = [
        (
            "Home",
            f"/?month={prev}",
            "Home: safe to spend today, the month-end projection, net "
            "worth, insight cards and last month's spending by category.",
            "dashboard",
            ("light", "dark"),
            True,
        ),
        (
            "Budgets",
            "/budgets/",
            "Budgets: daily, weekly and monthly budgets with rollover, and "
            "what's safe to spend today across them.",
            "budgets",
            ("light", "dark"),
            False,
        ),
        (
            "Sinking funds",
            "/budgets/funds/",
            "Sinking funds for holiday gifts, textbooks and a "
            "laptop: what to put by each month and whether each is on track.",
            "funds",
            ("light",),
            False,
        ),
        (
            "Goals",
            "/planning/goals/",
            "An emergency-fund goal tied to a savings account, with "
            "its monthly amount and progress.",
            "goals",
            ("light",),
            False,
        ),
        (
            "Monthly plan",
            "/planning/",
            "The monthly plan: income, recurring expenses, budgets, "
            "funds and goals, with a twelve-month cash-flow projection.",
            "plan",
            ("light",),
            False,
        ),
        (
            "Terms",
            "/planning/terms/",
            "Co-op and school terms: what each one earned, spent and "
            "left over, and a weekly allowance for the term under way.",
            "terms",
            ("light", "dark"),
            False,
        ),
        (
            "Runway",
            "/planning/runway/",
            "Runway: how long savings last at current spending, with and without planned income.",
            "runway",
            ("light",),
            False,
        ),
        (
            "Net worth",
            "/net-worth/",
            "Net worth over a year across cash, registered accounts "
            "and debt, in CAD with US dollars converted.",
            "net-worth",
            ("light", "dark"),
            False,
        ),
        (
            "Trends",
            f"/trends/?month={prev}",
            "Trends: the month-end projection, month over "
            "month, week over week, savings rate, top merchants and a spending calendar.",
            "trends",
            ("light", "dark"),
            True,
        ),
        (
            "Transactions",
            "/transactions/",
            "Transactions from every account, cleaned merchant "
            "names, linked transfers and categories you can change in place.",
            "transactions",
            ("light",),
            False,
        ),
        (
            "Contribution room",
            "/planning/contributions/",
            "TFSA and RRSP contribution room: CRA's figure, what has gone in and what's left.",
            "registered",
            ("light",),
            False,
        ),
    ]
    return [
        (Shot(name, path, caption, theme, feature), full)
        for name, path, caption, feature, themes, full in shots
        for theme in themes
    ]


# Pages whose URL holds an ID that changes with every seed: opened by clicking from a list.
IMPORT_SHOT = Shot(
    "Imported statement",
    "/imports/",
    "One month's CIBC Visa statement after import: cleaned merchant names and categories "
    "learned from earlier reviews, with undo.",
    "light",
    "imports",
)
ACCOUNT_SHOT = Shot(
    "TFSA account",
    "/banking/accounts/",
    "A TFSA's page: contribution room, balance history, money-weighted returns and holdings.",
    "light",
    "investments",
)
CHAT_SHOT = Shot(
    "AI chat",
    "/ai/chat/",
    "The AI assistant answers from numbers the app computes in Python, and lists what it "
    "looked at.",
    "light",
    "ai",
)
PROPOSAL_SHOT = Shot(
    "AI proposal",
    "/ai/chat/",
    "Told about a new co-op job in plain language, the assistant proposes the income and "
    "shows its effect; nothing changes until you confirm.",
    "light",
    "ai",
)
PLAID_PICKER_SHOT = Shot(
    "Plaid Link",
    "/plaid/",
    "Linking a bank through Plaid Link (Sandbox), read-only, with the user's own Plaid keys.",
    "light",
    "plaid",
)
PLAID_LINKED_SHOT = Shot(
    "Bank connections",
    "/plaid/",
    "Bank connections after linking Plaid's Sandbox bank: its accounts, last sync and status.",
    "light",
    "plaid",
)
SPECIAL_SHOTS = [
    IMPORT_SHOT,
    ACCOUNT_SHOT,
    CHAT_SHOT,
    PROPOSAL_SHOT,
    PLAID_PICKER_SHOT,
    PLAID_LINKED_SHOT,
]


def chromium_path():
    found = sorted(glob.glob("/opt/pw-browsers/chromium-*/chrome-linux*/chrome"))
    return found[-1] if found else None


def launch_args():
    """A cloud session's Chromium reaches cdn.plaid.com only through the agent proxy, while the
    dev server must stay direct."""
    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
    if not proxy:
        return []
    return [f"--proxy-server={proxy}", "--proxy-bypass-list=127.0.0.1;localhost"]


def manage(*args):
    env = {**os.environ, "DJANGO_DEBUG": "True"}
    python = ROOT / ".venv" / "bin" / "python"
    result = subprocess.run(
        [str(python), "manage.py", *args], cwd=ROOT, env=env, capture_output=True, text=True
    )
    if result.returncode != 0:
        # The commands print key hints, never keys; stderr is a Django error message.
        raise SystemExit(f"manage.py {args[0]} failed: {result.stderr.strip()[-500:]}")
    return result.stdout


def prepare(reset):
    # The dev keys and the demo user must never land in a real database: check before writing.
    manage(
        "shell",
        "-v0",
        "-c",
        "import sys; from apps.core.demo.guard import database_problem; "
        "problem = database_problem(); problem and sys.exit('Refusing to run: ' + problem)",
    )
    if reset:
        manage("seed_demo", "--reset")
        print("Recreated the demo user.")
    manage("seed_dev_credentials", "--email", privacy.DEMO_EMAIL)
    manage(
        "shell",
        "-v0",
        "-c",
        "from apps.users.models import User; from apps.core.audit import Actor; "
        "from apps.ai import services; "
        f"u = User.objects.get(email='{privacy.DEMO_EMAIL}'); "
        "services.set_enabled(Actor.for_user(u), True)",
    )
    print("Saved the dev keys on the demo user and turned AI on.")


try:
    from playwright.sync_api import TimeoutError as PlaywrightTimeout
except ImportError:  # --prepare and the tests don't need Playwright
    PlaywrightTimeout = TimeoutError


def press(page, locator):
    """Clicks a control in Plaid Link. Link animates between screens, and its overlay can
    report itself on top of a control for a moment; then the click is sent to the control."""
    locator.wait_for(timeout=60_000)
    page.wait_for_timeout(1000)
    try:
        locator.click(timeout=10_000)
    except PlaywrightTimeout:
        locator.dispatch_event("click")


class Capture:
    def __init__(self, page, base_url, out, secrets):
        self.page = page
        self.base_url = base_url.rstrip("/")
        self.out = out
        self.secrets = secrets
        self.entries = []

    def goto(self, path):
        response = self.page.goto(self.base_url + path)
        if response is None or response.status >= 400:
            raise RuntimeError(f"{path} answered {response and response.status}")
        self.settle()

    def settle(self):
        page = self.page
        page.wait_for_load_state("networkidle")
        page.evaluate("document.fonts.ready")
        if page.locator("canvas").count():
            page.wait_for_timeout(800)  # each chart fetches its numbers, then draws
        page.wait_for_timeout(300)

    def sign_in(self):
        self.page.goto(self.base_url + "/accounts/login/")
        self.page.fill("input[name=login]", privacy.DEMO_EMAIL)
        self.page.fill("input[name=password]", DEMO_PASSWORD)
        self.page.click("main form button[type=submit]")
        self.page.wait_for_load_state("networkidle")
        if "/accounts/login/" in self.page.url:
            raise SystemExit("Couldn't sign in the demo user: run manage.py seed_demo first.")

    def page_text_and_html(self):
        texts, htmls = [], []
        for frame in self.page.frames:
            try:
                texts.append(frame.locator("body").inner_text(timeout=5000))
                htmls.append(frame.content())
            except Exception:  # a frame that navigated away or never loaded
                continue
        return "\n".join(texts), "\n".join(htmls)

    def problems(self):
        """Things that make a shot not worth keeping: a flash message, an error, a spinner."""
        page = self.page
        found = []
        if page.locator("ul.messages:visible").count():
            found.append("a flash message is showing")
        if page.locator(".htmx-request:visible, .chat-wait-box:visible").count():
            found.append("something is still loading")
        return found

    def save(self, shot, full_page=False, allow=(), until=None):
        """`until`: with full_page, a selector whose element (and all below it) is left out."""
        text, html = self.page_text_and_html()
        findings = privacy.check_page(text, html, self.secrets)
        if findings:
            raise PrivacyError(
                f"{shot.filename}: refused to save, the page shows "
                + "; ".join(str(finding) for finding in findings)
            )
        issues = [issue for issue in self.problems() if issue not in allow]
        if issues:
            raise RuntimeError(f"{shot.filename}: {', '.join(issues)}")
        path = self.out / shot.filename
        height = VIEWPORT["height"]
        if full_page:
            # A window as tall as the page, rather than Playwright's full_page stitching: the
            # sidebar is sticky to the window, so stitching leaves it halfway down the image.
            height = self.page.evaluate("document.documentElement.scrollHeight")
            self.page.set_viewport_size({"width": VIEWPORT["width"], "height": height})
            self.settle()
            if until:
                top = self.page.locator(until).first.bounding_box()["y"]
                height = int(top) - 8
                self.page.set_viewport_size({"width": VIEWPORT["width"], "height": height})
                self.settle()
        try:
            self.page.screenshot(path=str(path))
        finally:
            self.page.set_viewport_size(VIEWPORT)
        self.entries.append(manifest.entry(shot, VIEWPORT["width"] * SCALE, height * SCALE))
        print(f"saved {path.name}")

    # ----- pages reached by clicking -----

    def imported_statement(self, shot):
        self.goto("/imports/")
        # The fullest CIBC Visa month among the latest statements reads best.
        href = self.page.evaluate(
            """() => {
                let best = null, most = -1;
                for (const row of document.querySelectorAll('main table tbody tr')) {
                    if (!row.innerText.includes('CIBC credit card CSV')) continue;
                    const match = row.innerText.match(/(\\d+) imported/);
                    const count = match ? Number(match[1]) : 0;
                    if (count > most) { most = count; best = row.querySelector('a').href; }
                }
                return best;
            }"""
        )
        if not href:
            raise RuntimeError("No CIBC import on /imports/.")
        self.page.goto(href)
        self.settle()
        self.save(shot)

    def tfsa_account(self, shot):
        self.goto("/banking/accounts/")
        self.page.get_by_role("link", name="Wealthsimple TFSA").first.click()
        self.settle()
        # Up to the investment activity card: the demo's TFSA has none, so it's an empty state.
        self.save(shot, full_page=True, until="main section:has(h2:text-is('Investment activity'))")

    # ----- AI -----

    def delete_chats(self):
        """The demo's earlier chats (from earlier runs) would crowd the "Your chats" list."""
        for _ in range(50):
            self.goto("/ai/chat/")
            delete = self.page.locator("aside.chat-list a", has_text="Delete")
            if not delete.count():
                return
            delete.first.click()
            self.page.wait_for_load_state("networkidle")
            self.page.get_by_role("button", name="Delete chat").click()
            self.page.wait_for_load_state("networkidle")

    def ask(self, text):
        self.goto("/ai/chat/")
        page = self.page
        before = page.locator(".chat-message.assistant").count()
        page.fill("#chat-message", text)
        page.click("#chat-form button[type=submit]")
        page.wait_for_function(
            """(before) => document.querySelectorAll('.chat-message.assistant').length > before
                || document.querySelector('#chat-panel .message.error')""",
            arg=before,
            timeout=AI_TIMEOUT_MS,
        )
        error = page.locator("#chat-panel .message.error")
        if error.count():
            raise RuntimeError(f"The chat answered with an error: {error.first.inner_text()}")
        page.wait_for_selector("#chat-form textarea:not([disabled])", timeout=AI_TIMEOUT_MS)
        # htmx swapped only the chat and pushed the chat's own URL: load it whole, so the
        # "Your chats" list beside it shows this chat too.
        page.wait_for_url("**/ai/chat/*/", timeout=10_000)
        page.reload()
        self.settle()

    def chat(self, shot):
        self.delete_chats()
        self.ask(CHAT_QUESTION)
        self.save(shot, full_page=True)

    def proposal(self, shot, keep):
        self.ask(PROPOSAL_REQUEST)
        bundle = self.page.locator("#chat-panel .proposal-bundle")
        if not bundle.count():
            answer = self.page.locator(".chat-message.assistant .chat-body").last.inner_text()
            raise RuntimeError(f"No proposal came back; the AI said: {answer[:300]}")
        self.save(shot, full_page=True)
        if not keep:
            # Leave the demo as it was: the proposal is rejected, never applied.
            self.page.locator("#chat-panel .proposal-bundle").last.locator(
                "form:has(input[name=decision][value=reject]) button"
            ).click()
            self.page.wait_for_load_state("networkidle")

    # ----- Plaid -----

    def linked(self):
        self.goto("/plaid/")
        return self.page.locator("section.linked-item").count() > 0

    def plaid(self, picker_shot, linked_shot):
        already = self.linked()
        page = self.page
        page.get_by_role("link", name="Link an institution").first.click()
        self.settle()
        page.get_by_role("button", name="Open Plaid Link").click()
        link = page.frame_locator("iframe[id^=plaid-link-iframe]")
        link.get_by_text("Continue without phone number").click(timeout=60_000)
        link.get_by_text("Select your institution").wait_for(timeout=60_000)
        # Link keeps a connection open, so the network never idles: give the logos time.
        page.wait_for_timeout(4000)
        self.save(picker_shot, allow=("something is still loading",))
        if already:
            print("A Sandbox bank is already linked: kept it, skipped linking another.")
        else:
            link.locator("input").first.fill("Tartan-Dominion")
            # The search result (an option), not the Sandbox banner's copy button.
            press(page, link.get_by_role("option", name="Tartan-Dominion Bank of Canada").first)
            link.get_by_text("Log into Tartan-Dominion").wait_for(timeout=60_000)
            link.locator("input[type=text]").first.fill("user_good")
            link.locator("input[type=password]").first.fill("pass_good")
            press(page, link.get_by_role("button", name="Submit"))
            press(page, link.get_by_role("button", name="Continue").first)
            press(page, link.get_by_role("button", name="Share data"))
            press(page, link.get_by_text("Finish without saving"))
            # The page exchanges Link's public token, then goes on to Bank connections.
            page.wait_for_url(lambda url: "/link/" not in url, timeout=120_000)
            self.settle()
            if not self.linked():
                raise RuntimeError("Plaid Link finished but no institution was linked.")
        # A fresh load, so the "linked" flash message isn't in the shot.
        self.goto("/plaid/")
        self.save(linked_shot, full_page=True)


def selected(shot, only):
    if not only:
        return True
    keys = {manifest.slug(shot.name), shot.filename.removesuffix(".png"), shot.feature}
    return bool(keys & {manifest.slug(name) for name in only})


def write_manifest(out, entries, today):
    path = out / "manifest.json"
    if path.exists():
        entries = manifest.merge(json.loads(path.read_text())["images"], entries)
    on = today.isoformat()
    path.write_text(manifest.to_json(entries, on))
    (out / "manifest.md").write_text(manifest.to_markdown(entries, on))
    return entries


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--out", default=str(HERE / "out"))
    parser.add_argument("--copy-to", help="Also copy the images and manifests here.")
    parser.add_argument("--only", nargs="+", help="Shot names, slugs or features to capture.")
    parser.add_argument("--skip-ai", action="store_true", help="Leave out the AI shots.")
    parser.add_argument("--skip-plaid", action="store_true", help="Leave out the Plaid shots.")
    parser.add_argument(
        "--keep-proposal",
        action="store_true",
        help="Leave the AI's proposal waiting instead of rejecting it.",
    )
    parser.add_argument(
        "--prepare",
        action="store_true",
        help="Store the dev keys on the demo user and turn AI on, then stop.",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="With --prepare: recreate the demo user first (seed_demo --reset).",
    )
    args = parser.parse_args(argv)

    if args.prepare:
        prepare(args.reset)
        return 0

    from playwright.sync_api import sync_playwright

    today = datetime.date.today()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    secrets = privacy.secrets_from(os.environ)
    statics = [(shot, full) for shot, full in static_shots(today) if selected(shot, args.only)]
    manifest.check_unique([shot for shot, _ in static_shots(today)] + SPECIAL_SHOTS)

    def wanted(shot):
        return selected(shot, args.only)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chromium_path(), args=launch_args())
        context = browser.new_context(
            viewport=VIEWPORT, device_scale_factor=SCALE, reduced_motion="reduce"
        )
        context.add_init_script(NO_CHART_ANIMATION)
        # Transactions asks the AI to label uncategorized rows as it loads; its waiting count
        # would then badge Assistant in every later shot. The capture's browser skips that run.
        context.route("**/ai/suggestions/run/", lambda route: route.abort())
        page = context.new_page()
        capture = Capture(page, args.base_url, out, secrets)
        try:
            capture.sign_in()
            others = [shot for shot in SPECIAL_SHOTS if wanted(shot) and shot.feature != "plaid"]
            if args.skip_ai:
                others = [shot for shot in others if shot.feature != "ai"]
            if (statics or others) and capture.linked():
                raise SystemExit(
                    "A Plaid Sandbox bank is linked, so its test accounts and transactions would "
                    "show in every page and AI answer: run `capture.py --prepare --reset` first."
                )
            for shot, full in statics:
                # Before loading: the charts read their colours from the theme as they draw.
                page.emulate_media(color_scheme=shot.theme)
                capture.goto(shot.path)
                if capture.problems():
                    # A one-time notice (a flash, or the AI's labelling suggestions finishing
                    # on Transactions) is gone on the next load.
                    page.wait_for_timeout(3000)
                    capture.goto(shot.path)
                capture.save(shot, full_page=full)
            page.emulate_media(color_scheme="light")
            if wanted(IMPORT_SHOT):
                capture.imported_statement(IMPORT_SHOT)
            if wanted(ACCOUNT_SHOT):
                capture.tfsa_account(ACCOUNT_SHOT)
            if not args.skip_ai and wanted(CHAT_SHOT):
                capture.chat(CHAT_SHOT)
            if not args.skip_ai and wanted(PROPOSAL_SHOT):
                capture.proposal(PROPOSAL_SHOT, args.keep_proposal)
            if not args.skip_plaid and (wanted(PLAID_PICKER_SHOT) or wanted(PLAID_LINKED_SHOT)):
                capture.plaid(PLAID_PICKER_SHOT, PLAID_LINKED_SHOT)
        except PrivacyError as error:
            print(f"PRIVACY: {error}", file=sys.stderr)
            return 2
        except Exception:
            # For a look at what went wrong; never part of the manifest (its name is no shot's).
            page.screenshot(path=str(out / "_failed.png"))
            raise
        finally:
            entries = write_manifest(out, capture.entries, today)
            browser.close()

    print(f"{len(capture.entries)} images saved, {len(entries)} in {out / 'manifest.json'}")
    if args.copy_to:
        target = Path(args.copy_to)
        target.mkdir(parents=True, exist_ok=True)
        for item in entries:
            shutil.copy2(out / item["file"], target / item["file"])
        for name in ("manifest.json", "manifest.md"):
            shutil.copy2(out / name, target / name)
        print(f"Copied to {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
