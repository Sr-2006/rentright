"""Tests for WP-17 print-ready full report (`GET /api/reports/{id}/print`)."""
import re
import sys
import time
from pathlib import Path

import pytest
from starlette.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SAMPLE_AGREEMENT = (
    "RENTAL AGREEMENT between Sri Ramesh and Ms. Ananya.\n\n"
    "1. Tenancy term is 11 months from 01 June 2026.\n\n"
    "2. Monthly rent is Rs. 25,000/- per month and security deposit is Rs. 2,50,000/-.\n\n"
    "3. If Lessee vacates early, the entire security deposit shall be forfeited.\n\n"
    "4. Lessee shall give 60 days notice; Lessor may give 30 days notice."
)


def _run_job(client: TestClient, text: str = SAMPLE_AGREEMENT, lang: str = "en") -> str:
    r = client.post("/api/analyze", data={"text": text, "area": "bengaluru", "language": lang})
    assert r.status_code == 202
    jid = r.json()["job_id"]
    for _ in range(50):
        st = client.get(f"/api/jobs/{jid}").json()
        if st["status"] in ("done", "failed"):
            assert st["status"] == "done", st
            return jid
        time.sleep(0.05)
    raise TimeoutError("Job did not finish in time")


@pytest.mark.unit
def test_contains_all_sections():
    from api.main import create_app
    from pipeline.llm import get_client

    client = TestClient(create_app(llm=get_client("fake")))
    jid = _run_job(client)
    res = client.get(f"/api/reports/{jid}/print?lang=en")
    assert res.status_code == 200
    assert "text/html" in res.headers["content-type"]
    html_body = res.text

    # Header with date & lawset version, Which law card, Key facts, Priorities, Flagged clauses,
    # Gaps, Money view, Calendar table, Negotiation wording, Privacy receipt, Disclaimer
    for marker in (
        "Lawset version",
        "Which law protects me",
        "Key facts",
        "Ask for these first",
        "Flagged clauses",
        "Not addressed in the text we read",
        "What does this cost me",
        "Key dates",
        "Negotiation wording",
        "Privacy &amp; safety receipt",
        "not legal advice",
        "notifications",
        "were not checked",
        "@page",
        "A4",
    ):
        assert marker in html_body, f"Missing print section/marker: {marker}"


@pytest.mark.unit
def test_escapes_all_user_derived_text():
    from api.main import create_app
    from pipeline.llm import get_client

    evil = '<script>alert("xss")</script>'
    injected_text = (
        "RENTAL AGREEMENT\n\n"
        "1. Tenancy is 11 months from 01 June 2026.\n\n"
        f"2. Monthly rent is Rs. 25,000/- and deposit Rs. 2,50,000/-. {evil}\n\n"
        f"3. Early exit forfeits deposit despite {evil}."
    )
    client = TestClient(create_app(llm=get_client("fake")))
    jid = _run_job(client, text=injected_text)
    res = client.get(f"/api/reports/{jid}/print?lang=en")
    assert res.status_code == 200
    assert "<script>" not in res.text
    assert "&lt;script&gt;" in res.text


@pytest.mark.unit
def test_no_external_urls_in_html():
    from api.main import create_app
    from pipeline.llm import get_client

    client = TestClient(create_app(llm=get_client("fake")))
    jid = _run_job(client)
    res = client.get(f"/api/reports/{jid}/print?lang=en")
    assert res.status_code == 200
    # Zero external script/img/stylesheet links (citation href anchors only allowed on official gov links or removed)
    assert not re.search(r"<(script|link|img)[^>]*(?:src|href)\s*=\s*['\"]https?://", res.text, re.IGNORECASE)
    assert "cdn" not in res.text.lower()


@pytest.mark.unit
def test_each_language_renders_with_declared_lang_attributes():
    from api.main import create_app
    from i18n.languages import CODES
    from i18n.translate import FakeTranslator
    from pipeline.llm import get_client

    client = TestClient(create_app(llm=get_client("fake"), translator=FakeTranslator()))
    jid = _run_job(client)
    for code in CODES:
        res = client.get(f"/api/reports/{jid}/print?lang={code}")
        assert res.status_code == 200
        assert f'lang="{code}"' in res.text, f"Missing lang attribute for {code}"

    # Large print 150% toggle supported
    res_lg = client.get(f"/api/reports/{jid}/print?lang=en&large=1")
    assert res_lg.status_code == 200
    assert "150%" in res_lg.text or "1.5rem" in res_lg.text


@pytest.mark.unit
def test_edited_facts_listed():
    from api.main import create_app
    from pipeline.llm import get_client

    client = TestClient(create_app(llm=get_client("fake")))
    jid = _run_job(client)
    ed = client.post(f"/api/reports/{jid}/facts", json={"monthly_rent": 27000})
    assert ed.status_code == 200

    res = client.get(f"/api/reports/{jid}/print?lang=en")
    assert res.status_code == 200
    assert "Edited by you" in res.text or "edited by you" in res.text
    assert "27,000" in res.text
