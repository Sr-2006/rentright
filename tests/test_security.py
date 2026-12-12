"""Security tests (L4): reflected XSS, CSP, security headers, HTML escaping."""
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote

import pytest
from starlette.testclient import TestClient

from api.main import create_app, share_sheet
from i18n.translate import FakeTranslator
from pipeline.llm.fake import FakeLLM
from pipeline.run import Answers, analyse
from tests.fixtures.sample_llm import responder

ROOT = Path(__file__).resolve().parent.parent
TEXT = (ROOT / "tests" / "fixtures" / "sample_agreement.txt").read_text(encoding="utf-8")


class _AttrParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.events: list[tuple[str, str]] = []
        self.inline_scripts: list[str] = []
        self._in_script = False
        self._script_has_src = False

    def handle_starttag(self, tag, attrs):
        attr_dict = dict(attrs)
        for k, _ in attrs:
            if k.lower().startswith("on"):
                self.events.append((tag, k))
        if tag.lower() == "script":
            self._in_script = True
            self._script_has_src = "src" in attr_dict

    def handle_data(self, data):
        if self._in_script and not self._script_has_src and data.strip():
            self.inline_scripts.append(data.strip())

    def handle_endtag(self, tag):
        if tag.lower() == "script":
            self._in_script = False
            self._script_has_src = False


def _make_done_job(client: TestClient) -> str:
    app = client.app
    job = app.state.rr.store.new("en")
    job.report = analyse(TEXT, Answers(completion_year=2019), FakeLLM(responder), FakeTranslator(), "en", current_year=2026)
    job.status = "done"
    job.stage = "done"
    return job.id


@pytest.mark.security
def test_share_rejects_bad_lang():
    app = create_app(FakeLLM(responder), FakeTranslator())
    client = TestClient(app)
    jid = _make_done_job(client)
    payload = quote("x onmouseover=alert(1) y")
    for path in (
        f"/api/reports/{jid}/share?lang={payload}",
        f"/api/reports/{jid}/share.txt?lang={payload}",
        f"/api/reports/{jid}?lang={payload}",
    ):
        res = client.get(path)
        assert res.status_code == 400, f"{path} returned {res.status_code}"
        assert "onmouseover" not in res.text


@pytest.mark.security
def test_share_output_has_no_event_handler_attributes():
    app = create_app(FakeLLM(responder), FakeTranslator())
    client = TestClient(app)
    jid = _make_done_job(client)
    res = client.get(f"/api/reports/{jid}/share?lang=en")
    assert res.status_code == 200
    parser = _AttrParser()
    parser.feed(res.text)
    assert parser.events == [], f"Found inline event handlers: {parser.events}"


@pytest.mark.security
def test_security_headers_present_on_api_and_static():
    app = create_app(FakeLLM(responder), FakeTranslator())
    client = TestClient(app)
    expected_csp = (
        "default-src 'self'; img-src 'self' data: blob:; "
        "style-src 'self' 'unsafe-inline'; script-src 'self'; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    )
    api_res = client.get("/api/health")
    assert api_res.headers.get("Content-Security-Policy") == expected_csp
    assert api_res.headers.get("X-Content-Type-Options") == "nosniff"
    assert api_res.headers.get("Referrer-Policy") == "no-referrer"
    assert api_res.headers.get("Cache-Control") == "no-store"

    static_res = client.get("/")
    assert static_res.status_code == 200
    assert static_res.headers.get("Content-Security-Policy") == expected_csp
    assert static_res.headers.get("X-Content-Type-Options") == "nosniff"
    assert static_res.headers.get("Referrer-Policy") == "no-referrer"


@pytest.mark.security
def test_csp_blocks_inline_script_in_share():
    app = create_app(FakeLLM(responder), FakeTranslator())
    client = TestClient(app)
    jid = _make_done_job(client)
    res = client.get(f"/api/reports/{jid}/share?lang=kn")
    assert res.status_code == 200
    parser = _AttrParser()
    parser.feed(res.text)
    assert parser.inline_scripts == [], f"Found inline scripts: {parser.inline_scripts}"
    assert "/print.js" in res.text


@pytest.mark.security
def test_report_text_fields_are_escaped():
    xss = "<img src=x onerror=alert(1)>"
    rep = analyse(TEXT, Answers(completion_year=2019), FakeLLM(responder), FakeTranslator(), "en", current_year=2026)
    for c in rep.clauses:
        if c.flags:
            c.flags[0].explanation.ask = f"Is {xss} allowed?"
            c.flags[0].message = f"Msg {xss}"
            c.number = f"1{xss}"
            break
    html_out = share_sheet(rep, None, "en")
    assert xss not in html_out
    assert "&lt;img src=x onerror=alert(1)&gt;" in html_out


@pytest.mark.security
def test_no_unescaped_lang_fstring_in_api():
    api_dir = ROOT / "api"
    for py_file in api_dir.rglob("*.py"):
        src = py_file.read_text(encoding="utf-8")
        # Catch unquoted or unescaped lang={...} in HTML strings
        bad = re.findall(r"lang=\{[^}]*\}", src)
        assert not bad, f"{py_file} has unescaped/unquoted lang= interpolation: {bad}"
