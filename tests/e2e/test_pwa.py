"""PWA shell, icons, offline banner, and budget tests for WP-18."""
import json
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from tests.e2e.conftest import launch_browser

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"


@pytest.mark.e2e
def test_service_worker_registers_and_shell_works_offline(live_server_url):
    with sync_playwright() as pw:
        browser = launch_browser(pw)
        ctx = browser.new_context()
        page = ctx.new_page()
        page.goto(live_server_url, wait_until="domcontentloaded")
        page.wait_for_function("() => !!document.querySelector('[data-t=tagline]').textContent.trim()")

        sw_ok = page.evaluate(
            """async () => {
              if (!('serviceWorker' in navigator)) return false;
              const race = Promise.race([navigator.serviceWorker.ready, new Promise((_, r) => setTimeout(() => r(new Error('timeout')), 5000))]);
              const reg = await race;
              return !!(reg && reg.active);
            }"""
        )
        assert sw_ok is True
        page.wait_for_selector("#preflight .pf-item", timeout=5000)

        # Simulate server unreachable on /api/health
        ctx.route("**/api/health", lambda route: route.abort())
        page.evaluate("() => checkHealth()")
        page.wait_for_selector("#offline-shell-banner:not([hidden])", timeout=5000)
        banner_txt = page.locator("#offline-shell-banner").inner_text()
        assert "not running" in banner_txt.lower()
        browser.close()


@pytest.mark.unit
def test_manifest_icons_exist():
    mf = json.loads((WEB / "manifest.webmanifest").read_text(encoding="utf-8"))
    icons = mf.get("icons", [])
    sizes = {ic.get("sizes") for ic in icons}
    assert "192x192" in sizes
    assert "512x512" in sizes
    assert any("maskable" in str(ic.get("purpose", "")) for ic in icons)
    for ic in icons:
        p = WEB / ic["src"]
        assert p.exists(), f"Missing icon file {p}"
        assert p.stat().st_size > 0

    assert (WEB / "sw.js").exists()
    js_bytes = sum((WEB / f).stat().st_size for f in ("app.js", "sw.js", "print.js"))
    css_bytes = (WEB / "app.css").stat().st_size
    assert js_bytes < 60 * 1024, f"JS budget exceeded: {js_bytes} bytes"
    assert css_bytes < 25 * 1024, f"CSS budget exceeded: {css_bytes} bytes"
