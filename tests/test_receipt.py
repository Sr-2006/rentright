"""Tests for WP-26 Privacy & safety receipt (`Report.receipt`)."""
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from api.main import create_app
from i18n.translate import FakeTranslator
from pipeline.llm.fake import FakeLLM
from pipeline.run import Answers, analyse
from tests.fixtures.sample_llm import responder

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_TEXT = (ROOT / "tests" / "fixtures" / "sample_agreement.txt").read_text(encoding="utf-8")


@pytest.mark.unit
def test_counts_match_pipeline_stats():
    rep = analyse(
        SAMPLE_TEXT,
        Answers(area="bengaluru", completion_year=2019),
        FakeLLM(responder),
        FakeTranslator(),
        "en",
        current_year=2026,
    )
    rc = rep.receipt
    assert rc is not None
    assert rc.runtime_location == "on this laptop"
    all_flags = [f for c in rep.clauses for f in c.flags] + rep.agreement_flags
    llm_kept = [f for f in all_flags if f.source == "llm"]
    assert rc.quotes_verified == len(llm_kept)
    assert rc.citations_shown == sum(len(f.citations) for f in all_flags)
    assert rc.all_citations_resolve is True
    assert rc.suggestions_generated >= len(all_flags) + rc.blocked_count
    assert rc.lawset_version == rep.model["lawset_version"]


@pytest.mark.security
def test_blocked_content_never_in_response():
    SECRET_HALLUCINATION = "SECRET_UNVERIFIED_CLAIM_XYZ_999"

    def _bad_responder(prompt_id, user):
        if prompt_id == "judge":
            return {
                "issue_found": True,
                "label": "CONFLICTS_WITH_BINDING_LAW",
                "entry_ids": ["FAKE-STATUTE-999"],
                "evidence": "hallucinated non-matching quote text",
                "reason": SECRET_HALLUCINATION,
            }
        return responder(prompt_id, user)

    app = create_app(FakeLLM(_bad_responder), FakeTranslator())
    with TestClient(app) as client:
        r = client.post("/api/analyze", data={"text": SAMPLE_TEXT, "area": "bengaluru", "year": "2019"})
        assert r.status_code == 202
        job_id = r.json()["job_id"]
        import time
        for _ in range(80):
            if client.get(f"/api/jobs/{job_id}").json()["status"] == "done":
                break
            time.sleep(0.05)
        raw_resp = client.get(f"/api/reports/{job_id}")
        assert SECRET_HALLUCINATION not in raw_resp.text
        assert "FAKE-STATUTE-999" not in raw_resp.text
        rep = raw_resp.json()["report"]
        assert rep["receipt"]["blocked_count"] >= 1
        assert rep["receipt"]["blocked_reason_counts"]


@pytest.mark.unit
def test_not_checked_list_present():
    rep = analyse(
        SAMPLE_TEXT,
        Answers(area="bengaluru", completion_year=2019),
        FakeLLM(responder),
        current_year=2026,
    )
    joined = " ".join(rep.receipt.not_checked).lower()
    for term in ("other states", "notification", "case law", "stamp duty", "pages"):
        assert term in joined
