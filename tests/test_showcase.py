"""The showcase capture script's pure parts (scripts/showcase/): the privacy check that refuses a
screenshot showing a dev key, another email or a long digit run, the manifest, and the shot list.
The capture itself runs against the dev server and is checked by running it."""

import datetime
import json
import sys
from pathlib import Path

import pytest

SHOWCASE = Path(__file__).resolve().parent.parent / "scripts" / "showcase"
sys.path.insert(0, str(SHOWCASE))

import capture  # noqa: E402
import manifest  # noqa: E402
import privacy  # noqa: E402

GROQ = "gsk_FAKEfakeFAKEfake12345abcdefXYZ"
PLAID = "fakeplaidsecret0123456789abc"


def test_secrets_come_from_the_set_variables_long_enough_to_check():
    environ = {
        "GROQ_API_KEY": GROQ,
        "PLAID_SECRET": PLAID,
        "PLAID_ENV": "sandbox",
        "CRON_SECRET": "short",
        "CLOUDFLARE_API_TOKEN": "",
        "UNRELATED": "x" * 40,
    }
    assert privacy.secrets_from(environ) == {"GROQ_API_KEY": GROQ, "PLAID_SECRET": PLAID}


def test_a_key_in_the_text_is_found_by_name_never_by_value():
    secrets = {"GROQ_API_KEY": GROQ, "PLAID_SECRET": PLAID}
    findings = privacy.secret_findings(f"Your key is {GROQ}.", secrets)
    assert [str(finding) for finding in findings] == ["secret: the value of GROQ_API_KEY"]
    assert GROQ not in str(findings)


def test_a_key_cut_off_by_the_layout_still_counts():
    secrets = {"PLAID_SECRET": PLAID}
    assert privacy.secret_findings(f"secret {PLAID[3:15]}…", secrets)
    # The last 4 characters, as the app's hints show them, are not a leak.
    assert privacy.secret_findings(f"Secret …{PLAID[-4:]}", secrets) == []


def test_only_the_demo_email_is_allowed():
    text = "Signed in as Demo@Example.com. Contact alex.smith+bank@gmail.com"
    assert [finding.detail for finding in privacy.email_findings(text)] == [
        "alex.smith+bank@gmail.com"
    ]


def test_a_urls_user_part_is_not_an_email():
    html = '<script>dsn="https://70ddbe2c1d3e@analytics.example.com/1"</script>'
    assert privacy.email_findings(html) == []
    assert privacy.email_findings('<a href="mailto:someone@bank.ca">') != []


@pytest.mark.parametrize(
    "text",
    [
        "Account 1234567",
        "Card 4500123412341234 charged",
        "Transit 0012345678",
    ],
)
def test_long_digit_runs_are_found_and_masked(text):
    findings = privacy.digit_findings(text)
    assert len(findings) == 1
    run = next(part for part in text.split() if part.isdigit())
    assert run not in str(findings[0])
    assert findings[0].detail.endswith(f"({len(run)} digits)")


@pytest.mark.parametrize(
    "text",
    [
        "Spent $1,395.92 of $1,471.69",
        "Plaid Checking ••••0000",
        "phone number 415-555-0011",
        "2026-12-04 and 123456",
        "Total 4,779.99 CAD",
    ],
)
def test_amounts_dates_masks_and_short_numbers_pass(text):
    assert privacy.digit_findings(text) == []


def test_the_html_is_checked_for_keys_and_emails_but_not_digit_runs():
    secrets = {"GROQ_API_KEY": GROQ}
    html = f'<input name="csrfmiddlewaretoken" value="a12345678b"><!-- {GROQ} --> x@y.org'
    findings = [str(finding) for finding in privacy.check_page("Hello", html, secrets)]
    assert findings == [
        "secret: the value of GROQ_API_KEY (in the HTML)",
        "email: x@y.org (in the HTML)",
    ]


def test_a_leak_in_the_text_is_reported_once():
    secrets = {"GROQ_API_KEY": GROQ}
    findings = privacy.check_page(GROQ, f"<p>{GROQ}</p>", secrets)
    assert [str(finding) for finding in findings] == ["secret: the value of GROQ_API_KEY"]


def test_a_clean_page_passes():
    text = "Home · demo@example.com · Net worth $8,579.00"
    assert privacy.check_page(text, f"<main>{text}</main>", {"GROQ_API_KEY": GROQ}) == []


def test_shot_filenames_are_slugs_with_the_theme():
    assert manifest.Shot("Net worth", "/net-worth/", "c", "dark").filename == "net-worth-dark.png"
    assert manifest.slug("AI chat & proposals!") == "ai-chat-proposals"


def test_two_shots_writing_one_file_are_refused():
    shot = manifest.Shot("Home", "/", "c")
    with pytest.raises(ValueError):
        manifest.check_unique([shot, manifest.Shot("home", "/?month=2026-11", "d")])
    manifest.check_unique([shot, manifest.Shot("Home", "/", "c", "dark")])


def test_manifest_json_and_markdown():
    shot = manifest.Shot("Budgets", "/budgets/", "Budgets | rollover", "light", "budgets")
    entries = [manifest.entry(shot, 2880, 1800)]
    data = json.loads(manifest.to_json(entries, "2026-12-04"))
    assert data == {
        "generated_on": "2026-12-04",
        "images": [
            {
                "file": "budgets-light.png",
                "name": "Budgets",
                "feature": "budgets",
                "page": "/budgets/",
                "theme": "light",
                "caption": "Budgets | rollover",
                "width": 2880,
                "height": 1800,
            }
        ],
    }
    markdown = manifest.to_markdown(entries, "2026-12-04")
    assert "| budgets-light.png | `/budgets/` | light | Budgets \\| rollover |" in markdown


def test_merge_keeps_the_earlier_order_and_adds_new_files_last():
    old = [{"file": "a.png", "caption": "old a"}, {"file": "b.png", "caption": "b"}]
    new = [{"file": "c.png", "caption": "c"}, {"file": "a.png", "caption": "new a"}]
    assert manifest.merge(old, new) == [
        {"file": "a.png", "caption": "new a"},
        {"file": "b.png", "caption": "b"},
        {"file": "c.png", "caption": "c"},
    ]


def test_previous_month_crosses_the_year():
    assert capture.previous_month(datetime.date(2026, 1, 3)) == "2025-12"
    assert capture.previous_month(datetime.date(2026, 12, 4)) == "2026-11"


def test_every_shot_has_a_unique_file_and_a_caption():
    shots = [shot for shot, _ in capture.static_shots(datetime.date(2026, 12, 4))]
    shots += capture.SPECIAL_SHOTS
    manifest.check_unique(shots)
    assert all(shot.caption and shot.feature and shot.theme in ("light", "dark") for shot in shots)
    assert "/?month=2026-11" in {shot.path for shot in shots}


def test_only_picks_shots_by_name_slug_file_or_feature():
    shot = manifest.Shot("Net worth", "/net-worth/", "c", "dark", "net-worth")
    assert capture.selected(shot, None)
    assert capture.selected(shot, ["Net worth"])
    assert capture.selected(shot, ["net-worth-dark"])
    assert not capture.selected(shot, ["budgets", "ai"])
    assert capture.selected(capture.CHAT_SHOT, ["ai"])
