"""Playwright E2E tests for WP-16 Report v2."""
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from tests.e2e.conftest import launch_browser

pytestmark = pytest.mark.e2e
SAMPLE = (Path(__file__).resolve().parent.parent / "fixtures" / "sample_agreement.txt").read_text(encoding="utf-8")


def _run_to_report(page, url: str, *, rent: str = "", lang: str = "en") -> None:
    page.goto(url, wait_until="networkidle")
    if lang != "en":
        page.select_option("#lang-select", lang)
        page.wait_for_timeout(200)
    page.click("#input-tabs [data-tab=paste]")
    page.fill("#text", SAMPLE)
    if rent:
        page.fill("input[name=rent]", rent)
    page.select_option("select[name=area]", "bengaluru")
    page.click("button[data-t=check]")
    page.wait_for_selector("#report:not([hidden])", timeout=20000)


def test_confirm_card_prefilled_for_low_confidence(live_server_url):
    with sync_playwright() as pw:
        b = launch_browser(pw)
        page = b.new_page(viewport={"width": 390, "height": 844})
        # Entering 35000 vs agreement 25000 creates rent_conflict -> pre-expanded yellow row
        _run_to_report(page, live_server_url, rent="35000")
        card = page.locator("#confirm-facts-card")
        assert card.is_visible()
        assert page.locator("#confirm-facts-card .confirm-warn").count() >= 1
        assert page.locator("#confirm-facts-card details[open]").count() >= 1
        # Inline edit updates report without reload (25000 -> 28000)
        edit_btn = page.locator("#confirm-facts-card [data-edit-field=monthly_rent]")
        edit_btn.click()
        page.fill("#confirm-facts-card input[name=edit_monthly_rent]", "28000")
        page.click("#confirm-facts-card [data-save-field=monthly_rent]")
        page.wait_for_function(
            "() => (document.querySelector('#confirm-facts-card')?.textContent || '').toLowerCase().includes('edited by you')",
            timeout=5000,
        )
        b.close()


def test_provenance_chips_present_and_accurate(live_server_url):
    with sync_playwright() as pw:
        b = launch_browser(pw)
        page = b.new_page(viewport={"width": 390, "height": 844})
        _run_to_report(page, live_server_url)
        page.click("[data-filter=all]")
        first_att = page.locator("#clauses > li:has(.dot.attention)").first
        first_att.locator("details").evaluate("d => d.open = true")
        first_att.locator(".prov-chip").first.wait_for(state="visible", timeout=5000)
        chips = first_att.locator(".prov-chip").all_inner_texts()
        assert any("Checked by rule" in c or "Read by the model" in c for c in chips)
        assert any("Provision" in c for c in chips)
        assert first_att.locator(".lawset-foot").count() >= 1
        first_att.locator(".prov-chip").first.click()
        page.wait_for_selector("#provenance-dlg[open]", timeout=3000)
        assert len(page.inner_text("#provenance-body")) > 10
        page.click("#provenance-dlg [data-t=close]")
        b.close()


def test_translation_banner_shown_for_unreviewed_languages_only(live_server_url):
    with sync_playwright() as pw:
        b = launch_browser(pw)
        page = b.new_page(viewport={"width": 390, "height": 844})
        _run_to_report(page, live_server_url, lang="en")
        assert not page.locator("#mt-banner").is_visible()
        page.select_option("#lang-select", "kn")
        page.wait_for_selector("#mt-banner:not([hidden])", timeout=10000)
        assert "English" in page.inner_text("#mt-banner") or "ಮೂಲ" in page.inner_text("#mt-banner")
        page.click("#mt-dismiss")
        assert not page.locator("#mt-banner").is_visible()
        b.close()


def test_side_by_side_toggle(live_server_url):
    with sync_playwright() as pw:
        b = launch_browser(pw)
        page = b.new_page(viewport={"width": 900, "height": 844})
        _run_to_report(page, live_server_url, lang="kn")
        page.wait_for_selector("#clauses > li details", timeout=5000)
        page.eval_on_selector("#clauses > li details", "d => d.open = true")
        toggle = page.locator("#clauses > li details .bilingual-toggle").first
        assert toggle.is_visible()
        toggle.click()
        sbs = page.locator("#clauses > li details .bilingual-en").first
        assert sbs.is_visible()
        assert len(sbs.inner_text().strip()) > 10
        b.close()


def test_search_and_next_flagged(live_server_url):
    with sync_playwright() as pw:
        b = launch_browser(pw)
        page = b.new_page(viewport={"width": 390, "height": 844})
        _run_to_report(page, live_server_url)
        page.click("[data-filter=all]")
        while page.locator("#clauses-more:visible").count():
            page.click("#clauses-more")
        total_all = page.locator("#clauses > li").count()
        assert total_all >= 10
        page.fill("#clause-search", "repaint")
        page.wait_for_timeout(150)
        filtered = page.locator("#clauses > li").count()
        assert 1 <= filtered < total_all
        page.fill("#clause-search", "")
        page.click("#expand-all")
        open_cnt = page.locator("#clauses > li details[open]").count()
        assert open_cnt == total_all
        page.click("#collapse-all")
        assert page.locator("#clauses > li details[open]").count() == 0
        page.click("#next-flagged")
        assert page.locator("#clauses > li details[open]").count() >= 1
        b.close()
