"""Showcase videos: records the five user stories in the spec (and a short looping clip of the
dashboard for the page's hero) on the demo account with Playwright, then cuts and encodes each
with ffmpeg into an H.264 MP4 under about 5 MB, with a poster JPEG and a manifest.

DEBUG dev server only, on the made-up demo account. It resets the demo itself between stories
(through capture.prepare: seed_demo --reset, the DEBUG dev keys, AI on), so run it from the repo
root with nothing else using the demo:

    .venv/bin/python scripts/showcase/record.py                       # every story
    .venv/bin/python scripts/showcase/record.py --only got-a-co-op-job  # some (slugs)

Captions, a visible cursor and a click ripple are drawn into the page by an init script
(elements styled through the CSSOM, which the app's CSP allows). Every page the video shows goes
through privacy.check_page at each pause; a hit throws the recording away (exit 2). The demo is
left reset (no Plaid link, no confirmed proposal) at the end.
"""

import argparse
import base64
import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import capture  # noqa: E402
import privacy  # noqa: E402
import video  # noqa: E402
from capture import PrivacyError  # noqa: E402


class Retake(RuntimeError):
    """The take went fine but isn't worth keeping (an awkward live AI answer): record again."""


try:
    from playwright.sync_api import Error as PlaywrightError
except ImportError:  # the tests don't need Playwright
    PlaywrightError = RuntimeError

VIEWPORT = {"width": video.WIDTH, "height": video.HEIGHT}
# Pauses, in ms: on a state worth reading, a short beat, and per typed character.
HOLD = 2200
BEAT = 700
TYPE_DELAY = 45

IMPORT_FILES = (
    ("bmo-chequing", "BMO Student Chequing"),
    ("cibc-visa", "CIBC Student Visa"),
    ("wealthsimple-cash", "Wealthsimple Cash"),
)
# The chat's note under an answer that quotes a number the app didn't work out.
UNCHECKED_NUMBER = "didn't come from the app's numbers"
# Takes of a story with a live AI answer, when the answer isn't one worth showing.
TAKES = 3
COOP_REQUEST = (
    "I got a co-op job at Northwind Labs! It pays $2,150 before tax every two weeks, "
    "from January 4 to April 30. Can you add it to my plan?"
)

# Runs in every frame of the recording's browser (Plaid Link's iframe too): a cursor dot that
# follows the real mouse events Playwright sends, a ripple on each press, and in the top frame
# a caption bar. The caption and cursor position survive navigations through sessionStorage.
# Flash messages (role=status) are taken out: the caption says what happened instead.
OVERLAY = r"""
(() => {
  const CAPTION_ROOM = 96;
  const isTop = window.top === window;
  const KEY = "__showcase_";
  const store = {
    get(name) {
      try { return JSON.parse(sessionStorage.getItem(KEY + name)); } catch { return null; }
    },
    set(name, value) {
      try { sessionStorage.setItem(KEY + name, JSON.stringify(value)); } catch {}
    },
  };
  const ready = (fn) => document.readyState === "loading"
    ? document.addEventListener("DOMContentLoaded", fn) : fn();
  ready(() => {
    if (isTop) document.querySelectorAll("ul.messages[role=status]").forEach((el) => el.remove());
    const root = document.documentElement;
    const dot = document.createElement("div");
    Object.assign(dot.style, {
      position: "fixed", left: "-100px", top: "-100px", width: "22px", height: "22px",
      margin: "-11px 0 0 -11px", borderRadius: "50%", background: "rgba(37, 52, 120, 0.55)",
      border: "2px solid #fff", boxShadow: "0 1px 5px rgba(0, 0, 0, 0.35)",
      pointerEvents: "none", zIndex: "2147483647",
    });
    root.appendChild(dot);
    const place = (x, y) => {
      dot.style.display = "block";
      dot.style.left = x + "px";
      dot.style.top = y + "px";
      if (isTop) store.set("cursor", [x, y]);
    };
    const saved = isTop && store.get("cursor");
    if (saved) place(saved[0], saved[1]);
    document.addEventListener("mousemove", (e) => place(e.clientX, e.clientY), true);
    document.addEventListener("mouseover", (e) => {
      if (e.target && e.target.tagName === "IFRAME") dot.style.display = "none";
    }, true);
    const ripple = (x, y) => {
      const ring = document.createElement("div");
      Object.assign(ring.style, {
        position: "fixed", left: x + "px", top: y + "px", width: "16px", height: "16px",
        margin: "-8px 0 0 -8px", borderRadius: "50%", border: "3px solid rgba(37, 99, 235, 0.9)",
        pointerEvents: "none", zIndex: "2147483647", opacity: "1",
        transition: "transform 450ms ease-out, opacity 450ms ease-out",
      });
      root.appendChild(ring);
      requestAnimationFrame(() => requestAnimationFrame(() => {
        ring.style.transform = "scale(3.2)";
        ring.style.opacity = "0";
      }));
      setTimeout(() => ring.remove(), 600);
    };
    window.__showcaseRipple = ripple;
    document.addEventListener("mousedown", (e) => ripple(e.clientX, e.clientY), true);
    if (!isTop) return;
    // A band across the bottom, like subtitles under a film, with room left under the page
    // so nothing ends up hidden behind it.
    const bar = document.createElement("div");
    Object.assign(bar.style, {
      position: "fixed", left: "0", right: "0", bottom: "0", padding: "17px 48px 19px",
      background: "rgba(17, 24, 39, 0.95)", color: "#fff", textAlign: "center",
      font: "600 22px/1.35 Inter, system-ui, -apple-system, 'Segoe UI', sans-serif",
      letterSpacing: "0.01em", pointerEvents: "none", zIndex: "2147483647", display: "none",
    });
    if (document.body) document.body.style.paddingBottom = CAPTION_ROOM + "px";
    root.appendChild(bar);
    window.__showcaseCaption = (text) => {
      store.set("caption", text || "");
      bar.textContent = text || "";
      bar.style.display = text ? "block" : "none";
    };
    window.__showcaseCaption(store.get("caption") || "");
  });
})();
"""

FIRST_LINE = """
(el) => {
  const box = el.getBoundingClientRect();
  const first = el.getClientRects()[0] || box;
  return [first.left - box.left + first.width / 2, first.top - box.top + first.height / 2];
}
"""

SMOOTH_SCROLL = """
([target, ms]) => new Promise((done) => {
  const from = window.scrollY;
  const max = document.documentElement.scrollHeight - window.innerHeight;
  const to = Math.max(0, Math.min(target, max));
  const start = performance.now();
  const ease = (t) => (t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2);
  const step = (now) => {
    const t = Math.min(1, (now - start) / ms);
    window.scrollTo(0, from + (to - from) * ease(t));
    if (t < 1) requestAnimationFrame(step); else done();
  };
  requestAnimationFrame(step);
})
"""


def run(command):
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"{command[0]} failed: {result.stderr.strip()[-800:]}")
    return result


def probe_duration(path):
    out = run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path]
    )
    return float(out.stdout.strip())


class Director:
    """Drives one recording: cursor moves, clicks, typing, scrolls, captions, and the timeline
    of what to keep. Every `hold` checks the page (privacy and problems) before pausing on it."""

    def __init__(self, page, capture_, timeline, started):
        self.page = page
        self.capture = capture_
        self.timeline = timeline
        self.started = started
        self.mouse = (VIEWPORT["width"] * 0.6, VIEWPORT["height"] * 0.55)
        self.allow = ()

    def now(self):
        return time.time() - self.started

    def wait(self, ms):
        self.page.wait_for_timeout(ms)

    def steady(self, action):
        """Runs `action`, again after the page finishes loading if a navigation (a click's,
        just starting) replaced the page under it."""
        for attempt in range(3):
            try:
                return action()
            except PlaywrightError as error:
                if "context was destroyed" not in str(error) or attempt == 2:
                    raise
                self.page.wait_for_load_state("networkidle")

    def caption(self, text):
        self.steady(
            lambda: self.page.evaluate(
                "(t) => window.__showcaseCaption && window.__showcaseCaption(t)", text
            )
        )

    def check(self):
        self.steady(self._check)

    def _check(self):
        self.page.wait_for_load_state("load")
        text, html = self.capture.page_text_and_html()
        findings = privacy.check_page(text, html, self.capture.secrets)
        if findings:
            raise PrivacyError(
                f"{self.page.url}: the video shows " + "; ".join(str(f) for f in findings)
            )
        issues = [issue for issue in self.problems() if issue not in self.allow]
        if issues:
            raise RuntimeError(f"{self.page.url}: {', '.join(issues)}")

    def problems(self):
        found = self.capture.problems()
        if self.page.locator(".message.error:visible, [role=alert].error:visible").count():
            found.append("an error message is showing")
        return found

    def hold(self, ms=HOLD):
        self.check()
        self.wait(ms)

    def settle(self):
        self.steady(self.capture.settle)

    def goto(self, path):
        self.steady(lambda: self.capture.goto(path))

    def scroll_to(self, locator, offset=110, ms=1100):
        top = self.page.evaluate(
            "(el) => el.getBoundingClientRect().top + window.scrollY", locator.element_handle()
        )
        self.page.evaluate(SMOOTH_SCROLL, [top - offset, ms])
        self.wait(250)

    def scroll_by(self, pixels, ms=1200):
        y = self.page.evaluate("window.scrollY")
        self.page.evaluate(SMOOTH_SCROLL, [y + pixels, ms])
        self.wait(250)

    def visible(self, locator):
        box = locator.bounding_box()
        return box and box["y"] >= 60 and box["y"] + box["height"] <= VIEWPORT["height"] - 110

    def move_to(self, locator, ms=650):
        locator.wait_for(state="visible", timeout=60_000)
        if not self.visible(locator):
            self.scroll_to(locator, offset=VIEWPORT["height"] // 3)
        box = locator.bounding_box()
        # A link that wraps onto two lines has a gap at its box's centre: aim at its first line.
        dx, dy = locator.evaluate(FIRST_LINE)
        x = box["x"] + dx
        y = box["y"] + dy
        x0, y0 = self.mouse
        steps = max(12, ms // 22)
        for index in range(1, steps + 1):
            t = index / steps
            eased = t * t * (3 - 2 * t)
            self.page.mouse.move(x0 + (x - x0) * eased, y0 + (y - y0) * eased)
            self.page.wait_for_timeout(12)
        self.mouse = (x, y)
        return x, y

    def click(self, locator, settle=True):
        x, y = self.move_to(locator)
        self.wait(300)
        self.page.mouse.click(x, y)
        if settle:
            # Long enough for a link's navigation to start before waiting for it to finish.
            self.wait(350)
            self.steady(lambda: self.page.wait_for_load_state("networkidle"))
            self.wait(150)

    def point_at(self, locator, ms=BEAT):
        """Moves the cursor to something worth looking at, without clicking."""
        self.move_to(locator)
        self.wait(ms)

    def type(self, locator, text):
        self.click(locator, settle=False)
        locator.press_sequentially(text, delay=TYPE_DELAY)

    def choose(self, select, label):
        """A native <select>'s popup isn't in the recording: point, ripple, then pick."""
        x, y = self.move_to(select)
        self.wait(250)
        self.page.evaluate("([x, y]) => window.__showcaseRipple(x, y)", [x, y])
        select.select_option(label=label)
        self.wait(450)

    def nav(self, name, fallback=None):
        """Clicks a sidebar item or section tab by its name, like a person would."""
        link = self.page.locator("nav a, .section-tabs a").filter(has_text=name)
        exact = [i for i in range(link.count()) if link.nth(i).inner_text().strip() == name]
        if exact and link.nth(exact[0]).is_visible():
            self.click(link.nth(exact[0]))
            self.settle()
        elif fallback:
            self.goto(fallback)
        else:
            raise RuntimeError(f"No visible link named {name!r} on {self.page.url}.")


# ----- the stories -----


def start_of_term(d):
    page = d.page
    d.goto("/imports/")
    d.caption("Start of term: December's statements from three banks are waiting to come in.")
    d.timeline.start(d.now())
    d.hold(2400)
    d.click(page.locator("main").get_by_role("link", name="Import a statement").first)
    d.settle()
    d.caption("Alex picks two CSV exports and a PDF, from BMO, CIBC and Wealthsimple.")
    files = [str(capture.ROOT / "scripts/showcase/samples" / name) for name in sample_names()]
    d.point_at(page.locator("input[type=file]"), 500)
    page.locator("input[type=file]").set_input_files(files)
    d.wait(BEAT)
    d.hold(1200)
    d.caption("Each file goes to its account. Files are read in memory, never saved.")
    rows = page.locator("form.upload table tbody tr")
    for index in range(rows.count()):
        row = rows.nth(index)
        name = row.locator("td").first.inner_text()
        account = next(label for key, label in IMPORT_FILES if name.startswith(key))
        d.choose(row.locator("select"), account)
    d.hold(1200)
    d.caption("One review for every file: cleaned merchant names and suggested categories.")
    d.click(page.get_by_role("button", name="Upload and review"), settle=False)
    page.wait_for_url("**/imports/review/**", timeout=60_000)
    d.settle()
    d.timeline.mark("poster", d.now() + 1)
    d.hold(2600)
    duplicate = page.locator("main .badge.warning", has_text="Already imported")
    if duplicate.count():
        d.point_at(duplicate.first, 400)
        d.caption("A row that was already imported last month is flagged and left out.")
        d.hold(2800)
    d.scroll_by(320)
    d.caption("Nothing is added until Alex confirms.")
    d.hold(1600)
    d.click(page.get_by_role("button", name="Import ticked rows"), settle=False)
    d.wait(500)
    # The review it lands on has nothing left to review: cut to the import list.
    d.timeline.cut(d.now())
    page.wait_for_url(lambda url: "/review/" in url, timeout=60_000)
    d.caption("Confirmed: the transactions are in, and each file is kept as its own import.")
    d.goto("/imports/")
    d.timeline.resume(d.now())
    d.hold(2800)
    d.caption("Picked the wrong file? An import can be undone in one step.")
    d.click(page.locator("main table tbody tr", has_text="CIBC Student Visa").first.locator("a"))
    d.settle()
    d.hold(2000)
    d.click(page.get_by_role("link", name="Undo this import"))
    d.settle()
    d.hold(1400)
    d.caption("Undone: its transactions are removed, and the import shows when.")
    d.click(page.get_by_role("button", name="Undo import"))
    d.settle()
    d.hold(2600)
    d.timeline.stop(d.now())


def sample_names():
    folder = capture.ROOT / "scripts" / "showcase" / "samples"
    names = sorted(path.name for path in folder.iterdir() if path.suffix in (".csv", ".pdf"))
    if len(names) != len(IMPORT_FILES):
        raise RuntimeError(f"Expected {len(IMPORT_FILES)} sample statements in {folder}.")
    return names


def can_i_spend_this(d):
    page = d.page
    d.goto("/")
    d.caption("Can I spend this? The dashboard answers first thing.")
    d.timeline.start(d.now())
    d.hold(2200)
    d.caption("Safe to spend today, after setting money aside for funds and goals.")
    d.point_at(page.locator("main").get_by_text("Safe to spend today").first, 400)
    d.hold(2600)
    d.caption("The month-end projection warns before the month goes over plan.")
    d.point_at(page.locator("main").get_by_text("Month-end projection").first, 300)
    d.hold(2400)
    d.caption("Insights flag a budget on pace to go over and a fund that's behind.")
    d.scroll_to(page.locator("main h2", has_text="Insights").first)
    d.hold(2800)
    d.page.evaluate(SMOOTH_SCROLL, [0, 800])
    d.caption("Budgets can be daily, weekly or monthly; what's left carries over.")
    d.goto("/budgets/")
    d.hold(1600)
    carried = page.locator("main").get_by_text("carried in").first
    if carried.count():
        d.point_at(carried, 300)
    d.hold(2400)
    d.caption("Goals: what to put by each month, and whether it's on track.")
    d.goto("/planning/goals/")
    d.hold(2800)
    d.caption("Sinking funds: holiday gifts, textbooks and a new laptop, each with its own pace.")
    tab = page.locator("main a", has_text="Sinking funds")
    if tab.count() and tab.first.is_visible():
        d.click(tab.first)
        d.settle()
    else:
        d.goto("/budgets/funds/")
    d.timeline.mark("poster", d.now())
    d.hold(3400)
    d.timeline.stop(d.now())


def dashboard_loop(d):
    """No cursor or caption: a quiet scroll down the dashboard and back, so it loops."""
    page = d.page
    # Last month: early in a month the spending chart is mostly rent.
    d.goto(f"/?month={capture.previous_month(datetime.date.today())}")
    page.evaluate("window.__showcaseCaption && window.__showcaseCaption('')")
    page.mouse.move(-50, -50)
    page.evaluate(
        "document.querySelectorAll('div[style*=\"2147483647\"]').forEach((e) => e.remove())"
    )
    d.timeline.start(d.now())
    d.hold(1600)
    d.page.evaluate(SMOOTH_SCROLL, [520, 2600])
    d.hold(1600)
    d.page.evaluate(SMOOTH_SCROLL, [0, 2600])
    d.wait(700)
    d.timeline.stop(d.now())


def wheres_my_money(d):
    page = d.page
    d.goto("/net-worth/")
    d.caption("Where's my money? Net worth across every account, in Canadian dollars.")
    d.timeline.start(d.now())
    d.timeline.mark("poster", d.now() + 1)
    d.hold(2800)
    d.caption("Cash, the TFSA and the credit card over a year; US dollars are converted.")
    d.scroll_by(380)
    d.hold(2800)
    d.page.evaluate(SMOOTH_SCROLL, [0, 700])
    d.caption("Every account in one place, from chequing to a TFSA.")
    d.nav("Accounts", "/banking/accounts/")
    d.hold(2200)
    d.caption("The TFSA: its contribution room, balance history and holdings.")
    d.click(page.get_by_role("link", name="Wealthsimple TFSA").first)
    d.settle()
    d.hold(2400)
    d.scroll_to(page.locator("main h2", has_text="Holdings").first, offset=330, ms=1600)
    d.hold(2600)
    d.caption("Contribution room: CRA's figure, what has gone in and what's left.")
    d.goto("/planning/contributions/")
    d.hold(2800)
    d.caption("Trends: where last month's spending went, and how it compares.")
    d.goto(f"/trends/?month={capture.previous_month(datetime.date.today())}")
    d.hold(2400)
    d.scroll_by(520, ms=1800)
    d.hold(2400)
    d.caption("Then the savings rate and the top merchants.")
    d.scroll_by(520, ms=1800)
    d.hold(2800)
    d.timeline.stop(d.now())


def got_a_co_op_job(d):
    page = d.page
    d.capture.delete_chats()
    d.goto("/planning/")
    projection = page.locator("main h2", has_text="Projected cash flow").first
    page.evaluate(SMOOTH_SCROLL, [0, 10])
    d.caption("Got a co-op job? First, Alex's cash-flow projection without it.")
    d.timeline.start(d.now())
    d.hold(1600)
    d.scroll_to(projection, offset=90, ms=1400)
    d.hold(2600)
    d.caption("Alex tells the AI assistant about the job, in plain words.")
    d.nav("Assistant", "/ai/chat/")
    d.wait(600)
    d.type(page.locator("#chat-message"), COOP_REQUEST)
    d.wait(BEAT)
    before = page.locator(".chat-message.assistant").count()
    d.click(page.locator("#chat-form button[type=submit]"), settle=False)
    d.allow = ("something is still loading",)
    d.wait(1500)
    d.timeline.cut(d.now())
    page.wait_for_function(
        """(before) => document.querySelectorAll('.chat-message.assistant').length > before
            || document.querySelector('#chat-panel .message.error')""",
        arg=before,
        timeout=capture.AI_TIMEOUT_MS,
    )
    page.wait_for_selector("#chat-form textarea:not([disabled])", timeout=capture.AI_TIMEOUT_MS)
    d.settle()
    d.allow = ()
    bundle = page.locator("#chat-panel .proposal-bundle").last
    if not bundle.count():
        answer = page.locator(".chat-message.assistant .chat-body").last.inner_text()
        raise RuntimeError(f"No proposal came back; the AI said: {answer[:300]}")
    answer = page.locator(".chat-message.assistant").last.inner_text()
    if UNCHECKED_NUMBER in answer:
        # The app flagged a number the AI made up: true to the app, but not the story. Leave
        # the demo as it was and take it again.
        bundle.locator("form:has(input[name=decision][value=reject]) button").click()
        page.wait_for_load_state("networkidle")
        raise Retake("the AI's answer has a number the app didn't compute")
    d.caption("It proposes the income and previews the effect. Nothing has changed yet.")
    page.evaluate(
        "(el) => window.scrollTo(0, el.getBoundingClientRect().top + window.scrollY - 330)",
        bundle.element_handle(),
    )
    d.wait(300)
    d.timeline.resume(d.now())
    d.check()
    d.wait(1200)
    d.scroll_to(bundle, offset=90, ms=1400)
    d.timeline.mark("poster", d.now() + 0.5)
    d.hold(3600)
    confirm = bundle.locator("form:has(input[name=decision][value=confirm]) button")
    if not d.visible(confirm):
        d.scroll_to(confirm, offset=VIEWPORT["height"] // 2, ms=1200)
        d.hold(1600)
    d.caption("The AI only proposes: Alex checks it, then confirms.")
    d.point_at(confirm, 900)
    d.click(confirm, settle=False)
    page.wait_for_load_state("networkidle")
    d.wait(500)
    # The panel comes back in place of the old one, scrolled to its top: cut to the
    # confirmed change.
    d.wait(400)
    d.timeline.cut(d.now())
    done = page.locator("#chat-panel .proposal-bundle .badge.success").last
    done.wait_for(timeout=30_000)
    page.evaluate(
        "(el) => window.scrollTo(0, el.getBoundingClientRect().top + window.scrollY - 300)",
        done.element_handle(),
    )
    d.wait(300)
    d.timeline.resume(d.now())
    d.caption("Confirmed. Only now is the co-op job added to the plan.")
    d.point_at(done, 300)
    d.hold(2400)
    d.caption("The change log shows what changed, and that the AI made it.")
    d.goto("/settings/changes/")
    d.hold(3200)
    d.caption("The co-op pay now lifts the cash-flow projection from January.")
    d.nav("Plan", "/planning/")
    d.scroll_to(page.locator("main h2", has_text="Projected cash flow").first, offset=90, ms=1400)
    january = page.locator("main tr", has_text="January").first.locator("td").nth(1)
    d.point_at(january, 300)
    d.hold(3200)
    d.timeline.stop(d.now())


def linking_a_bank(d):
    page = d.page
    if d.capture.linked():
        raise RuntimeError("A bank is already linked: the story needs a reset first.")
    d.caption("Linking a bank: through Plaid, with Alex's own Plaid keys.")
    d.timeline.start(d.now())
    d.hold(2400)
    d.click(page.get_by_role("link", name="Link an institution").first)
    d.settle()
    d.caption("Read-only access: nothing in the app can move money.")
    d.hold(1800)
    d.click(page.get_by_role("button", name="Open Plaid Link"), settle=False)
    # "Opening Plaid Link…" while Link loads is cut out.
    d.wait(400)
    d.timeline.cut(d.now())
    link = page.frame_locator("iframe[id^=plaid-link-iframe]")
    phone = link.get_by_text("Continue without phone number")
    phone.wait_for(timeout=60_000)
    d.caption("Plaid Link opens. This is Plaid's Sandbox, with a test bank.")
    d.wait(900)
    d.timeline.resume(d.now())
    d.wait(1600)
    d.click(phone, settle=False)
    link.get_by_text("Select your institution").wait_for(timeout=60_000)
    d.allow = ("something is still loading",)  # Link keeps a connection open
    d.wait(1500)
    d.check()
    search = link.locator("input").first
    d.type(search, "Tartan-Dominion")
    option = link.get_by_role("option", name="Tartan-Dominion Bank of Canada").first
    option.wait_for(timeout=60_000)
    d.wait(BEAT)
    d.click(option, settle=False)
    link.get_by_text("Log into Tartan-Dominion").wait_for(timeout=60_000)
    d.caption("Alex signs in at the bank, inside Plaid. The app never sees the password.")
    d.wait(1200)
    d.type(link.locator("input[type=text]").first, "user_good")
    d.type(link.locator("input[type=password]").first, "pass_good")
    d.wait(400)
    steps = (
        (link.get_by_role("button", name="Submit"), "Continue"),
        (link.get_by_role("button", name="Continue").first, "Share data"),
        (link.get_by_role("button", name="Share data").first, "Finish without saving"),
    )
    captions = {
        "Continue": "Alex picks the accounts to share with the app.",
        "Share data": "Plaid asks Alex to confirm what is shared.",
        "Finish without saving": "Alex skips Plaid's optional saved profile.",
    }
    for button, following in steps:
        d.click(button, settle=False)
        # Link's spinners between its screens are cut out.
        d.wait(500)
        d.timeline.cut(d.now())
        if following == "Finish without saving":
            target = link.get_by_text(following)
        else:
            target = link.get_by_role("button", name=following).first
        target.wait_for(timeout=60_000)
        if following in captions:
            d.caption(captions[following])
        d.wait(900)
        d.timeline.resume(d.now())
        d.check()
        d.wait(1800)
    d.click(link.get_by_text("Finish without saving"), settle=False)
    d.caption("Linked. The app reads the accounts and transactions.")
    d.wait(400)
    d.timeline.cut(d.now())
    page.wait_for_url(lambda url: "/link/" not in url, timeout=120_000)
    d.allow = ()
    plaid_shell("sync.sync_item(Actor.for_user(item.user), item, TimeBudget(90))")
    d.goto("/plaid/")
    d.timeline.resume(d.now())
    d.caption("Bank connections: the bank's accounts, the last sync and its status.")
    d.hold(2800)
    d.scroll_by(300)
    d.hold(2200)
    d.caption("Each shared account now shows under Accounts, marked Plaid.")
    d.nav("Accounts", "/banking/accounts/")
    d.point_at(page.locator("main a", has_text="Plaid Checking").first, 300)
    d.hold(2600)
    d.scroll_by(360)
    d.hold(2400)
    d.timeline.stop(d.now())


def plaid_shell(code):
    """Runs `code` in manage.py shell with `item` (the demo's Sandbox item), `client`, `sync`,
    `Actor` and `TimeBudget` at hand."""
    capture.manage(
        "shell",
        "-v0",
        "-c",
        "from apps.plaid_sync.models import PlaidItem; from apps.plaid_sync import client, sync; "
        "from apps.core.audit import Actor; from apps.core.timebudget import TimeBudget; "
        f"item = PlaidItem.objects.get(user__email='{privacy.DEMO_EMAIL}'); " + code,
    )


SCRIPTS = {
    "start-of-term": start_of_term,
    "can-i-spend-this": can_i_spend_this,
    "dashboard-loop": dashboard_loop,
    "wheres-my-money": wheres_my_money,
    "got-a-co-op-job": got_a_co_op_job,
    "linking-a-bank": linking_a_bank,
}


def reset(start):
    if start == video.HELD_BACK:
        capture.manage("seed_demo", "--reset", "--hold-back-samples")
        capture.prepare(reset=False)
    else:
        capture.prepare(reset=True)
    print(f"Reset the demo ({start}).")


class Screencast:
    """Chrome's screencast of one page (CDP Page.startScreencast): a JPEG each time the page
    repaints, up to 60 a second, saved with its timestamp. Playwright's own recorder squeezes
    the same frames into 1 Mbit/s VP8, which smears every scroll."""

    def __init__(self, context, page, folder):
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        self.frames = []
        self.cdp = context.new_cdp_session(page)
        self.cdp.on("Page.screencastFrame", self.frame)

    def frame(self, params):
        path = self.folder / f"{len(self.frames):06d}.jpg"
        path.write_bytes(base64.b64decode(params["data"]))
        self.frames.append((params["metadata"]["timestamp"], str(path)))
        try:
            self.cdp.send("Page.screencastFrameAck", {"sessionId": params["sessionId"]})
        except PlaywrightError:  # the take ended (a retake closes its page) mid-frame
            pass

    def start(self):
        self.cdp.send(
            "Page.startScreencast",
            {
                "format": "jpeg",
                "quality": 92,
                "maxWidth": VIEWPORT["width"],
                "maxHeight": VIEWPORT["height"],
                "everyNthFrame": 1,
            },
        )
        return time.time()

    def stop(self):
        self.cdp.send("Page.stopScreencast")
        return time.time()


def record(browser, story, base_url, secrets, raw_dir, state):
    """Records one story's screencast into raw_dir; returns (concat script path, timeline)."""
    context = browser.new_context(viewport=VIEWPORT, device_scale_factor=1, storage_state=state)
    context.add_init_script(capture.NO_CHART_ANIMATION)
    context.add_init_script(OVERLAY)
    context.route("**/ai/suggestions/run/", lambda route: route.abort())
    page = context.new_page()
    page.emulate_media(color_scheme="light")
    screencast = Screencast(context, page, raw_dir / story.slug)
    started = screencast.start()
    cap = capture.Capture(page, base_url, raw_dir, secrets)
    timeline = video.Timeline()
    director = Director(page, cap, timeline, started)
    if story.slug == "linking-a-bank":
        cap.goto("/plaid/")
    try:
        SCRIPTS[story.slug](director)
        director.wait(400)
        ended = screencast.stop()
    except Retake:
        context.close()
        raise
    except Exception:
        page.screenshot(path=str(raw_dir.parent / f"_failed-{story.slug}.png"))
        context.close()
        raise
    context.close()
    script = raw_dir / f"{story.slug}.ffconcat"
    script.write_text(video.concat_list(screencast.frames, started, ended))
    return script, timeline


def sign_in_state(browser, base_url):
    context = browser.new_context(viewport=VIEWPORT)
    page = context.new_page()
    capture.Capture(page, base_url, None, {}).sign_in()
    state = context.storage_state()
    context.close()
    return state


def encode(story, raw, timeline, out):
    if not timeline.segments:
        raise RuntimeError(f"{story.slug}: nothing was kept.")
    if timeline.duration > story.max_seconds:
        raise RuntimeError(
            f"{story.slug}: {timeline.duration:.1f} s, longer than {story.max_seconds} s."
        )
    target = out / story.filename
    crf = story.first_crf
    fade = 0 if story.loop else video.FADE_SECONDS
    while True:
        run(video.encode_command(raw, target, timeline.segments, crf, fade=fade))
        size = target.stat().st_size
        following = video.next_crf(crf, size, story.limit_bytes)
        if following is None:
            break
        crf = following
    if size > story.limit_bytes:
        raise RuntimeError(f"{story.slug}: {video.megabytes(size)} even at CRF {crf}.")
    duration = probe_duration(target)
    poster_at = timeline.output_time(timeline.marks.get("poster", timeline.segments[0][0] + 2.5))
    run(video.poster_command(target, min(poster_at, duration - 0.5), out / story.poster))
    return video.entry(story, duration, size, crf)


def write_manifest(out, entries, today):
    path = out / "manifest.json"
    if path.exists():
        entries = video.merge(json.loads(path.read_text())["videos"], entries)
    path.write_text(video.to_json(entries, today.isoformat()))
    (out / "manifest.md").write_text(video.to_markdown(entries, today.isoformat()))
    return entries


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--out", default=str(HERE / "out" / "videos"))
    parser.add_argument("--copy-to", help="Also copy the videos, posters and manifests here.")
    parser.add_argument("--only", nargs="+", help="Story slugs to record.")
    parser.add_argument(
        "--keep-raw", action="store_true", help="Keep the screencast frames in out/raw/."
    )
    args = parser.parse_args(argv)

    from playwright.sync_api import sync_playwright

    stories = video.select(args.only)
    today = datetime.date.today()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    raw_dir = Path(tempfile.mkdtemp(prefix="showcase-raw-", dir=out))
    secrets = privacy.secrets_from(os.environ)
    entries = []
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path=capture.chromium_path(), args=capture.launch_args()
            )
            try:
                for story, start in video.resets_before(stories):
                    if start:
                        reset(start)
                    state = sign_in_state(browser, args.base_url)
                    print(f"Recording {story.slug}…")
                    for take in range(1, TAKES + 1):
                        try:
                            raw, timeline = record(
                                browser, story, args.base_url, secrets, raw_dir, state
                            )
                            break
                        except Retake as reason:
                            if take == TAKES:
                                raise RuntimeError(
                                    f"{story.slug}: {reason}, {TAKES} times."
                                ) from None
                            print(f"Take {take} of {story.slug} thrown away: {reason}.")
                            # Start the next take from a clean demo, so the change log only
                            # shows the take that's kept.
                            reset(start or video.FRESH)
                            state = sign_in_state(browser, args.base_url)
                    item = encode(story, raw, timeline, out)
                    entries.append(item)
                    print(
                        f"saved {item['file']}: {item['duration_seconds']} s, "
                        f"{video.megabytes(item['size_bytes'])} (CRF {item['crf']})"
                    )
                    if args.keep_raw:
                        shutil.copytree(raw.parent, out / "raw", dirs_exist_ok=True)
                        (out / f"{story.slug}.timeline.json").write_text(
                            json.dumps(
                                {"segments": timeline.segments, "marks": timeline.marks}, indent=2
                            )
                        )
            finally:
                browser.close()
    except PrivacyError as error:
        print(f"PRIVACY: {error}", file=sys.stderr)
        return 2
    finally:
        all_entries = write_manifest(out, entries, today)
        if any(story.changes_demo for story in stories):
            reset(video.FRESH)
        shutil.rmtree(raw_dir, ignore_errors=True)

    print(f"{len(entries)} videos saved, {len(all_entries)} in {out / 'manifest.json'}")
    if args.copy_to:
        target = Path(args.copy_to)
        target.mkdir(parents=True, exist_ok=True)
        for item in all_entries:
            for name in (item["file"], item["poster"]):
                shutil.copy2(out / name, target / name)
        for name in ("manifest.json", "manifest.md"):
            shutil.copy2(out / name, target / name)
        print(f"Copied to {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
