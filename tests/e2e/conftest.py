"""Playwright + local Uvicorn server fixtures for end-to-end tests."""
import os
import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn

from api.main import create_app
from i18n.translate import FakeTranslator
from pipeline.llm.fake import FakeLLM
from tests.fixtures.sample_llm import responder


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _find_installed_chromium() -> str | None:
    if os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE"):
        return os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE")
    root = Path.home() / "AppData" / "Local" / "ms-playwright"
    if not root.exists():
        return None
    for pat in ("chromium_headless_shell-*/chrome-headless-shell-win64/chrome-headless-shell.exe", "chromium-*/chrome-win64/chrome.exe"):
        hits = sorted(root.glob(pat), reverse=True)
        if hits:
            return str(hits[0])
    return None


def launch_browser(pw):
    try:
        return pw.chromium.launch()
    except Exception:
        exe = _find_installed_chromium()
        if exe:
            return pw.chromium.launch(executable_path=exe)
        raise


@pytest.fixture
def live_server_url():
    """Start a local RentRight app on an ephemeral localhost port for Playwright."""
    port = _free_port()
    app = create_app(FakeLLM(responder), FakeTranslator())
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    deadline = time.monotonic() + 10.0
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    t.join(timeout=5.0)
