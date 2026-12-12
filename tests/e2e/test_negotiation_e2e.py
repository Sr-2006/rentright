"""Playwright E2E test for WP-24 Negotiation kit and Request-for-changes builder."""
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from tests.e2e.conftest import launch_browser

SAMPLE_TEXT = (Path(__file__).resolve().parents[2] / "eval" / "data" / "sample-001.txt").read_text(encoding="utf-8")


@pytest.mark.e2e
def test_select_three_items_builds_editable_bilingual_message(live_server_url):
    with sync_playwright() as pw:
        browser = launch_browser(pw)
        page = browser.new_page(viewport={"width": 1024, "height": 900})
        page.goto(live_server_url, wait_until="domcontentloaded")
        page.wait_for_function("() => !!document.querySelector('[data-t=tab_paste]').textContent.trim()")

        # Switch to Kannada so bilingual output has English + Kannada side by side
        page.select_option("#lang-select", "kn")
        page.wait_for_timeout(300)

        page.click("[data-tab=paste]")
        page.fill("#text", SAMPLE_TEXT)
        page.click("#questions button[type=submit]")
        page.wait_for_selector("#report:not([hidden])", timeout=15000)

        page.wait_for_selector("#neg-block:not([hidden])", timeout=5000)
        assert page.locator("#neg-list .neg-pick").count() >= 3
        checked = page.locator("#neg-list .neg-pick:checked").count()
        assert checked == 3

        page.click("#neg-compile")
        page.wait_for_selector("#neg-compiled:not([hidden])", timeout=5000)
        en_msg = page.input_value("#neg-msg-en")
        tr_msg = page.input_value("#neg-msg-tr")
        assert "This is a request, not a legal requirement." in en_msg
        assert tr_msg.strip() != ""
        assert page.locator("#neg-copy").is_visible()
        assert page.locator("#neg-wa").is_visible()

        # Verify textarea is editable before sending
        page.fill("#neg-msg-en", en_msg + "\nPS: Happy to discuss this weekend.")
        assert "Happy to discuss this weekend." in page.input_value("#neg-msg-en")
        browser.close()
