"""The design rules that hold across every page: templates stay CSP-safe (no inline styles or
scripts), the stylesheet ships with the static files, every colour pair in app.css meets
WCAG contrast in both themes, the spacing and type scales are defined before they're used,
and the vendored icon sprite holds exactly the icons the navigation names."""

import re
from pathlib import Path

import pytest
from django.contrib.staticfiles import finders

from apps.core import navigation

ROOT = Path(__file__).resolve().parent.parent
ALL_TEMPLATES = sorted((ROOT / "templates").rglob("*.html"))
# Emails aren't served by the app, so the CSP doesn't apply; mail clients ignore stylesheets and
# need inline styles, so they are checked for scripts and handlers only.
EMAIL_TEMPLATES = [p for p in ALL_TEMPLATES if "email" in p.relative_to(ROOT / "templates").parts]
TEMPLATES = [p for p in ALL_TEMPLATES if p not in EMAIL_TEMPLATES]
CSS = ROOT / "static" / "css" / "app.css"

# --- Templates: nothing the CSP would block -----------------------------------------------------

INLINE = {
    "style attribute": re.compile(r"\sstyle\s*="),
    "<style> element": re.compile(r"<style[\s>]", re.IGNORECASE),
    "inline <script>": re.compile(r"<script(?![^>]*\ssrc=)[^>]*>", re.IGNORECASE),
    "inline event handler": re.compile(r"\son[a-z]+\s*=", re.IGNORECASE),
}


def test_templates_exist():
    assert len(TEMPLATES) > 30


@pytest.mark.parametrize("template", TEMPLATES, ids=lambda p: str(p.relative_to(ROOT)))
def test_template_has_nothing_the_csp_blocks(template):
    html = template.read_text()
    found = [name for name, pattern in INLINE.items() if pattern.search(html)]
    assert not found, f"{template.name}: {', '.join(found)}"


@pytest.mark.parametrize("template", EMAIL_TEMPLATES, ids=lambda p: str(p.relative_to(ROOT)))
def test_email_template_has_no_script(template):
    html = template.read_text()
    found = [n for n in ("inline <script>", "inline event handler") if INLINE[n].search(html)]
    assert not found, f"{template.name}: {', '.join(found)}"


def test_email_templates_exist():
    assert len(EMAIL_TEMPLATES) >= 10


@pytest.mark.parametrize("asset", ["css/app.css", "js/layout.js", "js/forms.js"])
def test_layout_assets_exist(asset):
    path = finders.find(asset)
    assert path and Path(path).stat().st_size > 500


# --- Colour contrast ----------------------------------------------------------------------------

TOKEN = re.compile(r"^\s*--([a-z0-9-]+):\s*light-dark\((#[0-9a-f]{6}),\s*(#[0-9a-f]{6})\);", re.M)


def tokens():
    """{name: (light, dark)} for every light-dark() colour token in app.css."""
    return {name: (light, dark) for name, light, dark in TOKEN.findall(CSS.read_text())}


def luminance(hex_colour):
    channels = [int(hex_colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a, b):
    lighter, darker = sorted((luminance(a), luminance(b)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


TEXT = 4.5  # WCAG AA for body text
UI = 3.0  # WCAG AA for control borders, focus rings and chart marks

PAIRS = [
    # (foreground, background, minimum)
    *[("text", bg, TEXT) for bg in ("bg", "surface", "surface-2")],
    *[("text-muted", bg, TEXT) for bg in ("bg", "surface", "surface-2")],
    # links and the current bottom-bar item; links also sit in tinted messages and on the
    # faint fill (chat answers, proposals)
    *[("accent", bg, TEXT) for bg in ("bg", "surface", "surface-2", "accent-soft")],
    *[("accent", bg, TEXT) for bg in ("success-soft", "warning-soft", "danger-soft")],
    ("accent-hover", "bg", TEXT),
    ("accent-hover", "surface", TEXT),
    ("accent-contrast", "accent", TEXT),
    ("accent-contrast", "accent-hover", TEXT),
    ("danger", "surface", TEXT),
    ("danger", "danger-soft", TEXT),
    ("danger-contrast", "danger", TEXT),
    ("success", "surface", TEXT),
    ("success", "success-soft", TEXT),
    ("warning", "surface", TEXT),
    ("warning", "warning-soft", TEXT),
    # messages and callouts
    *[("text", bg, TEXT) for bg in ("accent-soft", "success-soft", "warning-soft", "danger-soft")],
    # field edges, wherever a field sits (a card, the page, a proposal's faint fill)
    *[("border-strong", bg, UI) for bg in ("surface", "bg", "surface-2")],
    # the current sidebar item's icon on its pill, and the tab row's underline on the page
    ("accent", "surface", UI),
    ("accent", "bg", UI),
    # a surface must read as lighter or darker than the page without an outline: not a WCAG
    # rule (it carries no meaning), so only "not identical" is checked
    ("surface", "bg", 1.03),
    ("surface-2", "surface", 1.1),
    ("focus", "surface-2", UI),
    ("focus", "bg", UI),
    ("focus", "surface", UI),
    # the AI suggestions progress bar
    ("accent", "surface-2", UI),
    ("chart-text", "surface", TEXT),
    *[(mark, "surface", UI) for mark in ("chart-income", "chart-expenses", "chart-net")],
    # the Trends page's spending calendar: day numbers on each shade
    *[("text", heat, TEXT) for heat in ("heat-1", "heat-2")],
    *[("accent-contrast", heat, TEXT) for heat in ("heat-3", "heat-4")],
    ("success", "surface", UI),
]


def test_every_pair_uses_a_defined_token():
    defined = tokens()
    used = {name for fg, bg, _ in PAIRS for name in (fg, bg)}
    assert used <= set(defined), used - set(defined)


@pytest.mark.parametrize("theme", [0, 1], ids=["light", "dark"])
@pytest.mark.parametrize("fg,bg,minimum", PAIRS, ids=[f"{fg}-on-{bg}" for fg, bg, _ in PAIRS])
def test_contrast(theme, fg, bg, minimum):
    colours = tokens()
    ratio = contrast(colours[fg][theme], colours[bg][theme])
    assert ratio >= minimum, f"{fg} on {bg}: {ratio:.2f}:1, needs {minimum}:1"


# --- Scales and icons ---------------------------------------------------------------------------


def test_spacing_and_type_scales_are_defined():
    css = CSS.read_text()
    defined = set(re.findall(r"^\s*(--[a-z0-9-]+):", css, re.M))
    assert {f"--space-{n}" for n in range(1, 9)} <= defined
    assert {f"--text-{s}" for s in ("xs", "sm", "base", "lg", "xl", "2xl", "3xl")} <= defined
    used = set(re.findall(r"var\((--[a-z0-9-]+)\)", css))
    assert used <= defined, used - defined


def test_stylesheet_rules_are_never_nested():
    # Native CSS nesting is valid, so a rule left open (a lost "}") silently nests every rule
    # after it and they stop matching. Rules sit at the top level or directly in an at-rule.
    css = re.sub(r"/\*.*?\*/", "", CSS.read_text(), flags=re.S)
    stack = []
    for match in re.finditer(r"([^{};]*)\{|\}", css):
        if match.group(0) == "}":
            assert stack, f"unmatched }} near {css[max(0, match.start() - 60) : match.start()]!r}"
            stack.pop()
            continue
        head = match.group(1).strip()
        at_rule = head.startswith("@")
        assert at_rule or all(stack), f"rule {head!r} is nested inside another rule"
        stack.append(at_rule)
    assert not stack, f"{len(stack)} block(s) left open at the end of app.css"


def test_stylesheet_keeps_surfaces_borderless():
    # Cards, stats, tables and empty states are set apart by space and a surface, not outlines.
    css = CSS.read_text()
    for selector in (".card", ".stat", ".table-scroll", ".empty", ".filters", "dl.details"):
        block = re.search(rf"^{re.escape(selector)} \{{(.*?)^\}}", css, re.M | re.S).group(1)
        assert "background: var(--surface)" in block, selector
        assert "border:" not in block and "box-shadow" not in block, selector


def rule(selector):
    """What the first rule for exactly this selector says."""
    return re.search(rf"^ *{re.escape(selector)} \{{(.*?)^ *\}}", CSS.read_text(), re.M | re.S)[1]


def test_a_key_number_fits_its_tile():
    """$7,396.53 or $12,353,075.43, on a tablet, beside the assistant or with the text set large:
    the figure takes its size from the tile's width, and never breaks before its last digits (the
    page's own rule breaks a long word anywhere)."""
    assert "container-type: inline-size" in rule(".stat")
    size = re.search(r"font-size: clamp\(1rem, ([\d.]+)cqi, ", rule(".stat dd"))
    # Measured: "$12,353,075.43" is 7.62 times its font size wide.
    assert float(size[1]) * 7.62 < 100
    assert "overflow-wrap: normal" in rule(".stat dd")
    assert "overflow-wrap: break-word" in rule(".stat dd.stat-note")


def test_a_finger_gets_bigger_press_areas_and_a_mouse_sees_no_change():
    """Everything in the Fingers section is for a phone or a touch screen: 44px buttons and
    fields, and areas that reach past what's drawn, without covering the button beside them."""
    css = (ROOT / "static/css/app.css").read_text()
    fingers = css.split("/* ---------- Fingers ---------- */")[1].split("/* ----------")[0]
    outside = re.sub(r"/\*.*?\*/", "", fingers, flags=re.S)
    media = "@media (max-width: 699px), (pointer: coarse) {"
    assert [line for line in outside.splitlines() if line and line[0] not in " }"] == [media] * 2
    assert "min-height: 2.75rem" in fingers
    assert re.search(r"\n  summary::before \{\s+inset-inline: 0;", fingers)


def test_the_spending_calendar_keeps_its_last_row_whole():
    """A table's last row has no line under it; the calendar's days are squares with edges."""
    css = (ROOT / "static/css/app.css").read_text()
    assert ":where(table:not(.heatmap)) > tbody > tr:last-child > td" in css
    assert not re.search(r"^tbody tr:last-child > td", css, flags=re.M)


def test_charts_appear_at_once_with_reduced_motion():
    script = (ROOT / "static/js/charts.js").read_text()
    reduced = 'if (window.matchMedia("(prefers-reduced-motion: reduce)").matches)'
    assert f"{reduced} window.Chart.defaults.animation = false" in script


def test_icon_sprite_holds_the_icons_in_use():
    """The navigation's, the palette's, and every {% icon "name" %} in the templates: nothing
    missing (it would draw as a blank) and nothing extra."""
    used = {section.icon for section in navigation.NAV}
    used |= {command["icon"] for command in navigation.commands(frozenset({"term_mode"}))}
    for template in (ROOT / "templates").rglob("*.html"):
        used |= set(re.findall(r'{% icon "([a-z0-9-]+)" %}', template.read_text()))
    sprite = Path(finders.find("vendor/icons.svg")).read_text()
    symbols = re.findall(r'<symbol id="([a-z0-9-]+)"', sprite)
    assert sorted(symbols) == sorted(used)
    # Shapes only: nothing in the sprite can run or load anything.
    assert not re.search(r"<script|\son[a-z]+\s*=|href\s*=|<style|<foreignObject", sprite, re.I)
    script = (ROOT / "scripts" / "vendor_assets.sh").read_text()
    listed = re.search(r"^ICONS=\(([^)]*)\)", script, re.M).group(1).split()
    assert listed == symbols


def test_contrast_maths():
    assert contrast("#000000", "#ffffff") == pytest.approx(21)
    assert contrast("#777777", "#ffffff") == pytest.approx(4.48, abs=0.01)


def test_a_phone_asks_before_a_typed_form_goes_and_a_computer_does_not():
    """A signal that lets nothing through would end on the browser's error page, with what was
    typed gone (tried in a browser: no answer, 3 and 7 seconds, offline and normal)."""
    script = (ROOT / "static/js/forms.js").read_text()
    assert 'window.matchMedia("(pointer: coarse)")' in script
    assert "if (TOUCH.matches && " in script and "hasTypedText(form)) {" in script
    assert 'method: "HEAD", cache: "no-store", signal: AbortSignal.timeout(patience)' in script


def test_a_phone_asks_before_the_import_review_goes_too():
    """It has picks and ticks and no typed text, so a dead signal lost them all (ISSUE-705)."""
    script = (ROOT / "static/js/forms.js").read_text()
    assert 'if ("keepPicks" in form.dataset) return true;' in script
    review = (ROOT / "templates/imports/import_group.html").read_text()
    assert '<form method="post" class="review" data-keep-picks ' in review
