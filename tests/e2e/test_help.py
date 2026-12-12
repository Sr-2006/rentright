"""Playwright E2E tests for WP-19 help screen."""
import pytest
from playwright.sync_api import sync_playwright

from tests.e2e.conftest import launch_browser


@pytest.mark.e2e
def test_tel_link_present(live_server_url):
    with sync_playwright() as pw:
        browser = launch_browser(pw)
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.goto(live_server_url, wait_until="domcontentloaded")
        page.wait_for_function("() => !!document.querySelector('[data-t=tagline]').textContent.trim()")

        # 1 tap from footer opens Help screen
        page.click("footer [data-nav=help]")
        page.wait_for_selector("#help:not([hidden])", timeout=5000)

        tel = page.locator("#help a[href='tel:15100']")
        assert tel.count() >= 1
        assert tel.first.is_visible()

        txt = page.locator("#help").inner_text()
        assert "Nyaya Degula" in txt
        assert "Bengaluru 560027" in txt
        assert "Free legal aid is available to those who qualify under the Legal Services Authorities Act." in txt
        assert "checked on" in txt.lower()
        assert "printed report" in txt.lower()
        browser.close()
