"""Playwright E2E tests for WP-26 Transparency, Evidence screen & Demo mode."""
import json

import pytest
from playwright.sync_api import sync_playwright

from tests.e2e.conftest import launch_browser

pytestmark = pytest.mark.e2e


def test_screen_renders_with_and_without_results_file(live_server_url):
    with sync_playwright() as pw:
        b = launch_browser(pw)
        page = b.new_page(viewport={"width": 390, "height": 844})

        # 1. Without eval/results/summary.json
        page.route(
            "**/api/evidence",
            lambda route: route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({
                    "available": False,
                    "how_to": "Run: python eval/run_eval.py --mode fake",
                    "hallucinated_citations_invariant": "0 by construction",
                    "coverage": {"total": 44, "review_required": 11, "kra_gated": 16},
                }),
            ),
        )
        page.goto(f"{live_server_url}/evidence", wait_until="networkidle")
        page.wait_for_selector("#evidence:not([hidden])", timeout=5000)
        txt1 = page.inner_text("#evidence")
        assert "run_eval.py" in txt1

        # 2. With summary.json data
        page.unroute("**/api/evidence")
        page.route(
            "**/api/evidence",
            lambda route: route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({
                    "available": True,
                    "lawset_version": "f0ba74379168",
                    "coverage": {"total": 44, "review_required": 11, "kra_gated": 16},
                    "summary": {
                        "seeded_issue_recall": 0.96,
                        "clean_control_fp_rate": 0.0,
                        "hallucinated_citations": 0,
                        "masking_recall": 1.0,
                        "layer_counts": {"unit": 120, "e2e": 21},
                    },
                    "baseline": [],
                }),
            ),
        )
        page.reload(wait_until="networkidle")
        page.wait_for_selector("#evidence:not([hidden])", timeout=5000)
        txt2 = page.inner_text("#evidence")
        assert "96%" in txt2 or "0.96" in txt2
        assert "44" in txt2
        b.close()


def test_reviewer_view_never_invents_chatbot_text(live_server_url):
    with sync_playwright() as pw:
        b = launch_browser(pw)
        page = b.new_page(viewport={"width": 390, "height": 844})
        page.goto(f"{live_server_url}/?demo=1", wait_until="networkidle")
        page.wait_for_selector("#report:not([hidden])", timeout=20000)
        # In demo mode, receipt is expanded and reviewer toggle is visible
        assert page.locator("#safety-receipt[open]").is_visible()
        assert "blocked" in page.inner_text("#safety-receipt").lower()
        rev = page.locator("#reviewer-toggle")
        assert rev.is_visible()
        rev.click()
        page.wait_for_selector("#reviewer-panel:not([hidden])", timeout=3000)
        # eval/baseline_web is empty -> never invent chatbot output!
        panel_txt = page.inner_text("#reviewer-panel").lower()
        assert "no user-collected" in panel_txt or "eval/baseline_web" in panel_txt
        b.close()
