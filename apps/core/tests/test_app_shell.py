"""Copia as an installed app (manifest and icons), files dropped on any page, and parts of a
page asked for after the session ended."""

from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.staticfiles import finders
from django.urls import reverse

pytestmark = pytest.mark.django_db


def test_the_manifest_needs_no_sign_in_and_its_icons_and_shortcuts_exist(client, alice):
    response = client.get("/manifest.webmanifest")
    assert response.status_code == 200
    assert response["Content-Type"] == "application/manifest+json"
    assert response["Cache-Control"] == "private, max-age=86400"
    assert "sessionid" not in response.cookies
    data = response.json()
    assert (data["name"], data["display"], data["start_url"]) == ("Copia", "standalone", "/")
    for icon in data["icons"]:
        assert finders.find(icon["src"].removeprefix(settings.STATIC_URL)), icon["src"]
    client.force_login(alice)
    for shortcut in data["shortcuts"]:
        assert client.get(shortcut["url"]).status_code == 200, shortcut["name"]


def test_pages_link_the_manifest_and_icons(client):
    page = client.get(reverse("account_login")).content.decode()
    assert '<link rel="manifest" href="/manifest.webmanifest">' in page
    assert "icons/icon.svg" in page and "apple-touch-icon.png" in page
    assert "js/drop.js" not in page and "drop-dialog" not in page


def test_no_service_worker_keeps_pages_on_the_device():
    for script in Path(settings.BASE_DIR, "static/js").glob("*.js"):
        assert "serviceWorker" not in script.read_text(), script.name


def test_a_file_can_be_dropped_on_any_signed_in_page(client, alice):
    client.force_login(alice)
    page = client.get(reverse("budget_list")).content.decode()
    assert "js/drop.js" in page
    assert f'data-url="{reverse("import_intake")}"' in page
    assert f'data-page="{reverse("import_upload")}"' in page


def test_a_part_of_a_page_reloads_it_once_signed_out(client, alice):
    url = reverse("import_intake")
    assert client.get(url).status_code == 302  # an ordinary request still goes to sign-in
    response = client.get(url, headers={"HX-Request": "true"})
    assert response.status_code == 204 and response["HX-Refresh"] == "true"
    client.force_login(alice)
    response = client.get(url, headers={"HX-Request": "true"})
    assert response.status_code == 200 and "HX-Refresh" not in response
