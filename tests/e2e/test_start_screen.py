"""Playwright E2E tests for WP-14 Start screen."""
import json
from pathlib import Path

import pytest
from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright

from tests.e2e.conftest import launch_browser

pytestmark = pytest.mark.e2e


def _make_blurry_jpeg(path: Path) -> Path:
    img = Image.new("RGB", (400, 500), (180, 180, 180))
    img.save(path, format="JPEG", quality=85)
    return path


def _make_sharp_jpeg(path: Path) -> Path:
    img = Image.new("RGB", (400, 500), (245, 245, 245))
    draw = ImageDraw.Draw(img)
    for y in range(20, 480, 18):
        draw.rectangle([20, y, 380, y + 6], fill=(20, 20, 20))
    img.save(path, format="JPEG", quality=92)
    return path


def test_preflight_shows_model_missing(live_server_url):
    with sync_playwright() as pw:
        b = launch_browser(pw)
        page = b.new_page(viewport={"width": 390, "height": 844})
        page.route(
            "**/api/health",
            lambda route: route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({
                    "llm": {"ok": False, "model": "qwen2.5:3b", "message": "Model not installed. Run: ollama pull qwen2.5:3b"},
                    "translator": {"ok": False, "name": None, "message": "IndicTrans2 missing"},
                    "ocr": {"ok": True, "languages": ["eng"]},
                }),
            ),
        )
        page.goto(live_server_url, wait_until="networkidle")
        pf = page.locator("#preflight")
        pf.wait_for(state="visible", timeout=5000)
        txt = pf.inner_text()
        assert "ollama pull" in txt.lower() or "model not ready" in txt.lower()
        assert page.locator("button[data-t=check]").is_enabled()
        b.close()


def test_three_tabs_visible_and_paste_reachable_without_expanding(live_server_url):
    with sync_playwright() as pw:
        b = launch_browser(pw)
        page = b.new_page(viewport={"width": 390, "height": 844})
        page.goto(live_server_url, wait_until="networkidle")
        for tab in ("photos", "files", "paste"):
            assert page.locator(f"#input-tabs [data-tab={tab}]").is_visible()
        page.click("#input-tabs [data-tab=paste]")
        assert page.locator("#text").is_visible()
        assert page.locator("#paste-count").is_visible()
        assert page.locator("#paste-btn").is_visible()
        b.close()


def test_blurry_photo_badge(live_server_url, tmp_path):
    blurry = _make_blurry_jpeg(tmp_path / "blurry.jpg")
    sharp = _make_sharp_jpeg(tmp_path / "sharp.jpg")
    with sync_playwright() as pw:
        b = launch_browser(pw)
        page = b.new_page(viewport={"width": 390, "height": 844})
        page.goto(live_server_url, wait_until="networkidle")
        page.set_input_files("#camera", [str(blurry), str(sharp)])
        page.wait_for_selector("#thumbs li .quality-badge", timeout=5000)
        badges = page.eval_on_selector_all("#thumbs li .quality-badge", "els => els.map(e => e.textContent.toLowerCase())")
        assert len(badges) == 2
        assert "blurry" in badges[0]
        assert "sharp" in badges[1]
        b.close()


def test_reload_restores_pages_and_resumes_polling(live_server_url, tmp_path):
    sharp = _make_sharp_jpeg(tmp_path / "p1.jpg")
    with sync_playwright() as pw:
        b = launch_browser(pw)
        page = b.new_page(viewport={"width": 390, "height": 844})
        page.goto(live_server_url, wait_until="networkidle")
        page.set_input_files("#camera", str(sharp))
        page.wait_for_selector("#thumbs li .quality-badge", timeout=5000)
        page.fill("input[name=rent]", "25000")
        page.reload(wait_until="networkidle")
        page.wait_for_selector("#thumbs li", timeout=5000)
        assert page.locator("#thumbs li").count() == 1
        assert "25" in page.input_value("input[name=rent]")
        # Clear photo before submitting text for polling resume test
        page.click("#clear-device")
        page.click("#input-tabs [data-tab=paste]")
        sample = (Path(__file__).resolve().parent.parent / "fixtures" / "sample_agreement.txt").read_text(encoding="utf-8")
        page.fill("#text", sample)
        page.click("button[data-t=check]")
        page.wait_for_selector("#progress:not([hidden]), #report:not([hidden])", timeout=10000)
        page.reload(wait_until="networkidle")
        page.wait_for_selector("#report:not([hidden])", timeout=20000)
        b.close()


def test_retry_with_same_photos_after_failure(live_server_url, tmp_path):
    sharp = _make_sharp_jpeg(tmp_path / "p1.jpg")
    call_count = 0
    retry_has_file = False
    with sync_playwright() as pw:
        b = launch_browser(pw)
        page = b.new_page(viewport={"width": 390, "height": 844})

        def _handle_analyze(route):
            nonlocal call_count, retry_has_file
            call_count += 1
            if call_count == 1:
                route.fulfill(
                    status=503,
                    content_type="application/json",
                    body=json.dumps({"error": {"code": "llm_unavailable", "message": "Model paused cleanly."}}),
                )
            else:
                body = route.request.post_data_buffer or b""
                retry_has_file = b'name="files"' in body
                route.fulfill(
                    status=202,
                    content_type="application/json",
                    body=json.dumps({"job_id": "retry-job-1", "status": "queued"}),
                )

        page.route("**/api/analyze", _handle_analyze)
        page.route(
            "**/api/jobs/retry-job-1",
            lambda route: route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({"job_id": "retry-job-1", "status": "queued", "stage": "reading_pages", "done": 0, "total": 1}),
            ),
        )
        page.goto(live_server_url, wait_until="networkidle")
        page.set_input_files("#camera", str(sharp))
        page.wait_for_selector("#thumbs li", timeout=5000)
        page.click("button[data-t=check]")
        page.wait_for_selector("#failed:not([hidden])", timeout=5000)
        assert "Model paused cleanly." in page.inner_text("#fail-msg")
        page.click("#retry-same")
        page.wait_for_selector("#progress:not([hidden])", timeout=10000)
        assert call_count == 2
        assert retry_has_file
        b.close()


def test_validation_messages_from_422(live_server_url):
    with sync_playwright() as pw:
        b = launch_browser(pw)
        page = b.new_page(viewport={"width": 390, "height": 844})
        page.route(
            "**/api/analyze",
            lambda route: route.fulfill(
                status=422,
                content_type="application/json",
                body=json.dumps({"error": {"code": "validation_error", "field": "rent", "message": "Monthly rent looks invalid."}}),
            ),
        )
        page.goto(live_server_url, wait_until="networkidle")
        page.click("#input-tabs [data-tab=paste]")
        page.fill("#text", "1. Monthly rent is Rs 25,000.")
        page.click("button[data-t=check]")
        err_el = page.locator("[data-field-error=rent]")
        err_el.wait_for(state="visible", timeout=5000)
        assert "Monthly rent looks invalid." in err_el.inner_text()
        b.close()


def test_demo_button_produces_report(live_server_url):
    with sync_playwright() as pw:
        b = launch_browser(pw)
        page = b.new_page(viewport={"width": 390, "height": 844})
        page.goto(live_server_url, wait_until="networkidle")
        page.click("#demo-btn")
        page.wait_for_selector("#report:not([hidden])", timeout=20000)
        assert "synthetic" in page.inner_text("#report").lower()
        b.close()


def test_no_horizontal_scroll_390_and_320_widths(live_server_url):
    with sync_playwright() as pw:
        b = launch_browser(pw)
        for width in (390, 320):
            page = b.new_page(viewport={"width": width, "height": 844})
            page.goto(live_server_url, wait_until="networkidle")
            sw = page.evaluate("document.documentElement.scrollWidth")
            iw = page.evaluate("window.innerWidth")
            assert sw <= iw, f"Horizontal overflow at {width}px: scrollWidth={sw} > innerWidth={iw}"
            page.close()
        b.close()


def test_all_targets_at_least_44px(live_server_url):
    with sync_playwright() as pw:
        b = launch_browser(pw)
        page = b.new_page(viewport={"width": 390, "height": 844})
        page.goto(live_server_url, wait_until="networkidle")
        small = page.evaluate("""() => {
            const bad = [];
            document.querySelectorAll('#start button, #start [role=tab], #start label.choice, #start select, #start input:not([hidden]):not([type=radio])').forEach(el => {
                const r = el.getBoundingClientRect();
                if (r.width > 0 && r.height > 0 && r.height < 44) bad.push({tag: el.tagName, id: el.id, h: r.height});
            });
            return bad;
        }""")
        assert small == [], f"Interactive elements shorter than 44px: {small}"
        b.close()
