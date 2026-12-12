"""Accessibility E2E tests for WP-18."""
import json
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from tests.e2e.conftest import launch_browser

SAMPLE_TEXT = (ROOT := Path(__file__).resolve().parents[2]) / "eval" / "data" / "sample-001.txt"


def _analyze_to_report(page, url: str) -> None:
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_function("() => !!document.querySelector('[data-t=tab_paste]').textContent.trim()")
    page.click("[data-tab=paste]")
    page.fill("#text", SAMPLE_TEXT.read_text(encoding="utf-8"))
    page.click("#questions button[type=submit]")
    page.wait_for_selector("#report:not([hidden])", timeout=15000)


@pytest.mark.e2e
def test_axe_no_serious_or_critical_violations_on_each_screen(live_server_url):
    from axe_playwright_python.sync_playwright import Axe

    with sync_playwright() as pw:
        browser = launch_browser(pw)
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.goto(live_server_url, wait_until="domcontentloaded")
        page.wait_for_function("() => !!document.querySelector('[data-t=tagline]').textContent.trim()")

        # Semantic landmarks + skip link + single h1
        assert page.locator("header").count() == 1
        assert page.locator("main").count() == 1
        assert page.locator("footer").count() == 1
        assert page.locator("a.skip-link").count() == 1
        assert page.locator("h1:visible").count() == 1

        res_start = Axe().run(page).response
        bad_start = [v for v in res_start.get("violations", []) if v.get("impact") in ("serious", "critical")]
        assert bad_start == [], json.dumps(bad_start, indent=2)

        _analyze_to_report(page, live_server_url)
        res_rep = Axe().run(page).response
        bad_rep = [v for v in res_rep.get("violations", []) if v.get("impact") in ("serious", "critical")]
        assert bad_rep == [], json.dumps(bad_rep, indent=2)
        browser.close()


@pytest.mark.e2e
def test_focus_trap_and_return_in_dialogs(live_server_url):
    with sync_playwright() as pw:
        browser = launch_browser(pw)
        page = browser.new_page(viewport={"width": 390, "height": 844})
        _analyze_to_report(page, live_server_url)
        page.locator("#clauses > li.has-flags summary").first.click()

        first_cite = page.locator("#clauses .cite-btn").first
        first_cite.scroll_into_view_if_needed()
        first_cite.focus()
        first_cite.click()
        page.wait_for_selector("#law[open]", timeout=5000)
        in_dlg = page.evaluate("() => document.querySelector('#law').contains(document.activeElement)")
        assert in_dlg is True

        # Escape closes and restores focus to triggering button
        page.keyboard.press("Escape")
        page.wait_for_function("() => !document.querySelector('#law').open")
        returned = page.evaluate("() => document.activeElement && document.activeElement.classList.contains('cite-btn')")
        assert returned is True
        browser.close()


@pytest.mark.e2e
def test_200_percent_zoom_no_horizontal_scroll(live_server_url):
    with sync_playwright() as pw:
        browser = launch_browser(pw)
        page = browser.new_page(viewport={"width": 375, "height": 812})
        page.goto(live_server_url, wait_until="domcontentloaded")
        page.wait_for_function("() => !!document.querySelector('[data-t=tagline]').textContent.trim()")
        page.evaluate("() => { document.documentElement.style.fontSize = '200%'; }")
        overflow_start = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
        assert overflow_start <= 2, f"Start horizontal overflow at 200% zoom: {overflow_start}px"

        _analyze_to_report(page, live_server_url)
        page.evaluate("() => { document.documentElement.style.fontSize = '200%'; }")
        overflow_rep = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
        assert overflow_rep <= 2, f"Report horizontal overflow at 200% zoom: {overflow_rep}px"
        browser.close()


@pytest.mark.e2e
def test_severity_not_colour_only(live_server_url):
    with sync_playwright() as pw:
        browser = launch_browser(pw)
        page = browser.new_page()
        _analyze_to_report(page, live_server_url)
        first_clause_summary = page.locator("#clauses > li.has-flags summary").first
        assert first_clause_summary.locator(".sev-icon").count() >= 1
        first_clause_summary.click()
        first_badge = page.locator("#clauses .label").first
        assert first_badge.locator(".sev-icon").count() >= 1
        assert len(first_badge.inner_text().strip()) >= 4
        browser.close()


@pytest.mark.e2e
def test_every_non_english_string_has_lang_attribute(live_server_url):
    with sync_playwright() as pw:
        browser = launch_browser(pw)
        page = browser.new_page()
        page.goto(live_server_url, wait_until="domcontentloaded")
        page.wait_for_function("() => !!document.querySelector('[data-t=tagline]').textContent.trim()")
        page.select_option("#lang-select", "kn")
        page.wait_for_function("() => document.documentElement.lang === 'kn'")
        assert page.locator("#app[lang='kn']").count() == 1
        opt_langs = page.evaluate(
            "() => [...document.querySelectorAll('#lang-select option')].every(o => !!o.getAttribute('lang'))"
        )
        assert opt_langs is True
        browser.close()
