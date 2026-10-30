"""The design rules that hold across every page: templates stay CSP-safe (no inline styles or
scripts), the stylesheet ships with the static files, and every colour pair in app.css meets
WCAG contrast in both themes."""

import re
from pathlib import Path

import pytest
from django.contrib.staticfiles import finders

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


@pytest.mark.parametrize("asset", ["css/app.css", "js/layout.js"])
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
    *[("accent", bg, TEXT) for bg in ("bg", "surface", "accent-soft")],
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
    ("border-strong", "surface", UI),
    ("border-strong", "bg", UI),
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


def test_contrast_maths():
    assert contrast("#000000", "#ffffff") == pytest.approx(21)
    assert contrast("#777777", "#ffffff") == pytest.approx(4.48, abs=0.01)
