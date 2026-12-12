"""Playwright E2E tests for WP-27 Move-in and move-out Condition record (browser-only)."""
import base64
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from tests.e2e.conftest import launch_browser

_PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAoAAAAKCAYAAACNMs+9AAAAFUlEQVR42mP8z8BQz0AEYBxVSF+FABJADveWkH6oAAAAAElFTkSuQmCC"
)


def _sample_png(tmp_path: Path, name: str = "wall.png") -> Path:
    p = tmp_path / name
    p.write_bytes(_PNG_1X1)
    return p


@pytest.mark.e2e
def test_add_room_item_photo_persists_after_reload(live_server_url, tmp_path):
    img = _sample_png(tmp_path, "bedroom_wall.png")
    with sync_playwright() as pw:
        browser = launch_browser(pw)
        page = browser.new_page(viewport={"width": 1024, "height": 900})
        page.goto(live_server_url, wait_until="domcontentloaded")
        page.wait_for_function("() => !!document.querySelector('[data-t=tagline]').textContent.trim()")

        page.click("[data-nav=condition]")
        page.wait_for_selector("#condition:not([hidden])", timeout=5000)

        page.fill("#cond-meter-electricity", "1234")
        page.select_option("#cond-item-status-bedroom-walls", "minor")
        page.fill("#cond-item-note-bedroom-walls", "Hairline crack near window")
        page.set_input_files("#cond-photo-bedroom-movein", str(img))
        page.wait_for_selector("#cond-photos-bedroom-movein .cond-thumb", timeout=5000)
        page.wait_for_timeout(600)

        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector("#condition:not([hidden])", timeout=5000)
        page.wait_for_selector("#cond-photos-bedroom-movein .cond-thumb", timeout=5000)
        assert page.input_value("#cond-meter-electricity") == "1234"
        assert page.input_value("#cond-item-note-bedroom-walls") == "Hairline crack near window"
        browser.close()


@pytest.mark.e2e
def test_hashes_listed_in_print_view(live_server_url, tmp_path):
    img = _sample_png(tmp_path, "kitchen.png")
    with sync_playwright() as pw:
        browser = launch_browser(pw)
        page = browser.new_page(viewport={"width": 1024, "height": 900})
        page.goto(f"{live_server_url}/condition", wait_until="domcontentloaded")
        page.wait_for_selector("#condition:not([hidden])", timeout=5000)

        page.set_input_files("#cond-photo-kitchen-movein", str(img))
        page.wait_for_selector("#cond-photos-kitchen-movein .cond-hash", timeout=5000)
        sha_txt = page.locator("#cond-photos-kitchen-movein .cond-hash").first.inner_text()
        assert len(sha_txt.strip()) >= 16

        page.click("#cond-print-preview")
        page.wait_for_selector("#cond-print-sheet:not([hidden])", timeout=5000)
        sheet_txt = page.locator("#cond-print-sheet").inner_text()
        assert "self-made record, not a notarised one" in sheet_txt.lower()
        assert sha_txt.strip()[:12] in sheet_txt
        browser.close()


@pytest.mark.e2e
def test_no_network_requests_made(live_server_url, tmp_path):
    img = _sample_png(tmp_path, "living.png")
    with sync_playwright() as pw:
        browser = launch_browser(pw)
        page = browser.new_page(viewport={"width": 1024, "height": 900})
        page.goto(f"{live_server_url}/condition", wait_until="domcontentloaded")
        page.wait_for_selector("#condition:not([hidden])", timeout=5000)

        api_calls: list[str] = []
        page.on("request", lambda req: api_calls.append(req.url) if "/api" in req.url else None)

        page.fill("#cond-custom-room", "Study")
        page.click("#cond-add-room")
        page.fill("#cond-meter-water", "450")
        page.set_input_files("#cond-photo-living-movein", str(img))
        page.wait_for_selector("#cond-photos-living-movein .cond-thumb", timeout=5000)
        page.click("#cond-print-preview")
        page.wait_for_timeout(300)

        assert api_calls == [], f"Unexpected /api calls during condition record: {api_calls}"
        browser.close()


@pytest.mark.e2e
def test_move_out_side_by_side(live_server_url, tmp_path):
    img_in = _sample_png(tmp_path, "movein.png")
    img_out = _sample_png(tmp_path, "moveout.png")
    with sync_playwright() as pw:
        browser = launch_browser(pw)
        page = browser.new_page(viewport={"width": 1024, "height": 900})
        page.goto(f"{live_server_url}/condition", wait_until="domcontentloaded")
        page.wait_for_selector("#condition:not([hidden])", timeout=5000)

        page.set_input_files("#cond-photo-bathroom-movein", str(img_in))
        page.wait_for_selector("#cond-photos-bathroom-movein .cond-thumb", timeout=5000)

        page.click("#cond-mode-moveout")
        page.wait_for_selector("#cond-photo-bathroom-moveout", timeout=5000)
        page.set_input_files("#cond-photo-bathroom-moveout", str(img_out))
        page.wait_for_selector("#cond-photos-bathroom-moveout .cond-thumb", timeout=5000)

        assert page.locator("#cond-room-bathroom .cond-side-by-side").count() == 1
        assert page.locator("#cond-photos-bathroom-movein .cond-thumb").count() == 1
        assert page.locator("#cond-photos-bathroom-moveout .cond-thumb").count() == 1
        browser.close()


@pytest.mark.e2e
def test_wipe_clears_indexeddb(live_server_url, tmp_path):
    img = _sample_png(tmp_path, "balcony.png")
    with sync_playwright() as pw:
        browser = launch_browser(pw)
        page = browser.new_page(viewport={"width": 1024, "height": 900})
        page.goto(f"{live_server_url}/condition", wait_until="domcontentloaded")
        page.wait_for_selector("#condition:not([hidden])", timeout=5000)

        page.fill("#cond-meter-gas", "88")
        page.set_input_files("#cond-photo-balcony-movein", str(img))
        page.wait_for_selector("#cond-photos-balcony-movein .cond-thumb", timeout=5000)

        page.click("#cond-wipe")
        page.wait_for_timeout(300)
        assert page.locator("#cond-photos-balcony-movein .cond-thumb").count() == 0
        assert page.input_value("#cond-meter-gas") == ""

        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector("#condition:not([hidden])", timeout=5000)
        assert page.locator("#cond-photos-balcony-movein .cond-thumb").count() == 0
        browser.close()
