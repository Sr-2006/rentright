"""Playwright E2E tests for WP-15 Progress screen."""
import json

import pytest
from playwright.sync_api import sync_playwright

from tests.e2e.conftest import launch_browser

pytestmark = pytest.mark.e2e


def _start_pasted_job(page, url: str) -> None:
    page.goto(url, wait_until="networkidle")
    page.click("#input-tabs [data-tab=paste]")
    page.fill("#text", "1. Monthly rent is Rs. 25,000/- per month. 2. Security deposit is Rs. 2,50,000/-.")
    page.click("button[data-t=check]")


def test_404_stops_polling_and_offers_retry(live_server_url):
    poll_count = 0
    with sync_playwright() as pw:
        b = launch_browser(pw)
        page = b.new_page(viewport={"width": 390, "height": 844})
        page.route(
            "**/api/analyze",
            lambda route: route.fulfill(
                status=202,
                content_type="application/json",
                body=json.dumps({"job_id": "expired-1", "status": "queued"}),
            ),
        )

        def _poll(route):
            nonlocal poll_count
            poll_count += 1
            route.fulfill(
                status=404,
                content_type="application/json",
                body=json.dumps({"error": {"code": "job_not_found", "message": "Expired"}}),
            )

        page.route("**/api/jobs/expired-1", _poll)
        _start_pasted_job(page, live_server_url)
        page.wait_for_selector("#failed:not([hidden])", timeout=5000)
        msg = page.inner_text("#fail-msg").lower()
        assert "expired" in msg and ("still on this phone" in msg or "run it again" in msg)
        assert page.locator("#retry-same").is_visible()
        before = poll_count
        page.wait_for_timeout(1800)
        assert poll_count == before
        b.close()


def test_network_loss_shows_retrying_then_recovers(live_server_url):
    calls = 0
    with sync_playwright() as pw:
        b = launch_browser(pw)
        page = b.new_page(viewport={"width": 390, "height": 844})
        page.route(
            "**/api/analyze",
            lambda route: route.fulfill(
                status=202,
                content_type="application/json",
                body=json.dumps({"job_id": "net-1", "status": "queued"}),
            ),
        )

        def _poll(route):
            nonlocal calls
            calls += 1
            if calls <= 2:
                route.abort()
            else:
                route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps({
                        "job_id": "net-1", "status": "running", "stage": "checking_law",
                        "done": 4, "total": 10, "elapsed_s": 5.0, "eta_s": 7.5,
                    }),
                )

        page.route("**/api/jobs/net-1", _poll)
        _start_pasted_job(page, live_server_url)
        page.wait_for_selector("#progress:not([hidden])", timeout=5000)
        page.wait_for_function(
            "() => (document.querySelector('#net-status')?.textContent || '').toLowerCase().includes('connection lost')",
            timeout=5000,
        )
        page.wait_for_function(
            "() => (document.querySelector('#progress-detail')?.textContent || '').includes('4') && document.querySelector('#net-status')?.hidden",
            timeout=8000,
        )
        b.close()


def test_cancel_button_returns_to_start(live_server_url):
    cancelled = False
    with sync_playwright() as pw:
        b = launch_browser(pw)
        page = b.new_page(viewport={"width": 390, "height": 844})
        page.route(
            "**/api/analyze",
            lambda route: route.fulfill(
                status=202,
                content_type="application/json",
                body=json.dumps({"job_id": "cancel-1", "status": "queued"}),
            ),
        )
        page.route(
            "**/api/jobs/cancel-1",
            lambda route: route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({"job_id": "cancel-1", "status": "running", "stage": "finding_clauses", "done": 1, "total": 5}),
            ),
        )

        def _cancel(route):
            nonlocal cancelled
            cancelled = True
            route.fulfill(status=200, content_type="application/json", body=json.dumps({"cancelled": True}))

        page.route("**/api/jobs/cancel-1/cancel", _cancel)
        _start_pasted_job(page, live_server_url)
        page.wait_for_selector("#cancel-job", timeout=5000)
        page.click("#cancel-job")
        page.wait_for_selector("#start:not([hidden])", timeout=5000)
        assert cancelled
        b.close()


def test_progress_bar_and_queue_position_rendered(live_server_url):
    with sync_playwright() as pw:
        b = launch_browser(pw)
        page = b.new_page(viewport={"width": 390, "height": 844})
        page.route(
            "**/api/analyze",
            lambda route: route.fulfill(
                status=202,
                content_type="application/json",
                body=json.dumps({"job_id": "q-1", "status": "queued"}),
            ),
        )
        page.route(
            "**/api/jobs/q-1",
            lambda route: route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({
                    "job_id": "q-1", "status": "running", "stage": "checking_law",
                    "done": 7, "total": 17, "queue_position": 2, "elapsed_s": 12.0, "eta_s": 18.0,
                }),
            ),
        )
        _start_pasted_job(page, live_server_url)
        page.wait_for_selector("#progress:not([hidden])", timeout=5000)
        page.wait_for_function("() => (document.querySelector('#progress-detail')?.textContent || '').includes('7')", timeout=5000)
        assert "17" in page.inner_text("#progress-detail")
        assert "2" in page.inner_text("#queue-pos")
        assert page.locator("#progress-bar").is_visible()
        b.close()


def test_live_region_present_and_polite(live_server_url):
    with sync_playwright() as pw:
        b = launch_browser(pw)
        page = b.new_page(viewport={"width": 390, "height": 844})
        page.goto(live_server_url, wait_until="networkidle")
        live = page.locator("#progress-live")
        assert live.get_attribute("role") == "status"
        assert live.get_attribute("aria-live") == "polite"
        b.close()


def test_focus_moves_to_heading_on_screen_change(live_server_url):
    with sync_playwright() as pw:
        b = launch_browser(pw)
        page = b.new_page(viewport={"width": 390, "height": 844})
        page.route(
            "**/api/analyze",
            lambda route: route.fulfill(
                status=202,
                content_type="application/json",
                body=json.dumps({"job_id": "focus-1", "status": "queued"}),
            ),
        )
        page.route(
            "**/api/jobs/focus-1",
            lambda route: route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({"job_id": "focus-1", "status": "running", "stage": "checking_law", "done": 1, "total": 4}),
            ),
        )
        _start_pasted_job(page, live_server_url)
        page.wait_for_selector("#progress:not([hidden])", timeout=5000)
        focused_id = page.evaluate("document.activeElement && document.activeElement.id")
        assert focused_id == "progress-heading"
        b.close()


def test_polling_stops_after_deadline(live_server_url):
    poll_count = 0
    with sync_playwright() as pw:
        b = launch_browser(pw)
        page = b.new_page(viewport={"width": 390, "height": 844})
        page.add_init_script("window.RR_WATCHDOG_MS = 400;")
        page.route(
            "**/api/analyze",
            lambda route: route.fulfill(
                status=202,
                content_type="application/json",
                body=json.dumps({"job_id": "wd-1", "status": "queued"}),
            ),
        )

        def _poll(route):
            nonlocal poll_count
            poll_count += 1
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({"job_id": "wd-1", "status": "running", "stage": "checking_law", "done": 1, "total": 10}),
            )

        page.route("**/api/jobs/wd-1", _poll)
        _start_pasted_job(page, live_server_url)
        page.wait_for_selector("#failed:not([hidden])", timeout=5000)
        before = poll_count
        page.wait_for_timeout(1500)
        assert poll_count == before
        b.close()
