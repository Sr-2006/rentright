"""Tests for WP-25 Myth check (`data/myths.json`, `pipeline/myths.py`, `pipeline/ask.py`)."""
import json
import re
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from api.main import create_app
from i18n.translate import FakeTranslator
from pipeline.lawset import default_lawset, default_refset
from pipeline.llm.fake import FakeLLM
from pipeline.run import Answers, analyse
from tests.fixtures.sample_llm import responder

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_TEXT = (ROOT / "tests" / "fixtures" / "sample_agreement.txt").read_text(encoding="utf-8")

MYTH_PHRASINGS = {
    "MYTH-DEPOSIT-CAP-KARNATAKA": [
        "Karnataka made a 2 month deposit cap in 2026",
        "Does Karnataka cap security deposit at 2 months?",
        "Two month deposit limit in Bangalore under new rule",
        "2026 amendment capped rental deposits at 2 months",
        "Is deposit above 2 months illegal in Karnataka?",
        "Karnataka do mahine deposit cap niyam",
    ],
    "MYTH-30-DAY-REFUND": [
        "The law says the deposit must come back in 30 days",
        "Is there a 30 day deposit refund rule?",
        "Landlord must return security deposit within 30 days by law",
        "Karnataka 30-day deposit return rule",
        "Does law require deposit refund in 30 days?",
        "30 days me deposit refund hona chahiye law",
    ],
    "MYTH-KRA-PROTECTS-ALL": [
        "The Karnataka Rent Act protects every tenant",
        "Does the Karnataka Rent Act apply to all houses in Bengaluru?",
        "KRA covers every rented flat in Karnataka",
        "Every tenant in Bangalore is protected by the Karnataka Rent Act",
        "Karnataka Rent Act applies to all residential leases",
        "Rent Act covers every home in Karnataka",
    ],
    "MYTH-UNREGISTERED-ANY-LENGTH": [
        "A lease of any length is valid without registration",
        "Is a 3 year unregistered lease valid?",
        "You never need to register a rental agreement of any duration",
        "Even a 24 month lease is valid without registration",
        "Registration is optional for leases of any length",
        "Unregistered 5 year lease is fully valid",
    ],
    "MYTH-11-MONTH-NO-RISK": [
        "An 11-month agreement means no legal risk",
        "With an 11 month agreement nothing can bind the tenant",
        "Eleven month rent agreement has zero legal risk",
        "11-month agreement means landlord cannot claim anything",
        "11 month lease means no risk at all",
        "11 months rental means completely risk free",
    ],
}


@pytest.mark.unit
def test_each_myth_matches_its_phrasings():
    from pipeline.myths import load_myths, match_myth

    myths = load_myths()
    assert len(myths) >= 5
    for mid, phrasings in MYTH_PHRASINGS.items():
        assert len(phrasings) >= 6
        for q in phrasings:
            res = match_myth(q)
            assert res is not None, f"{q!r} did not match any myth"
            assert res.id == mid, f"{q!r} matched {res.id} instead of {mid}"


@pytest.mark.unit
def test_verdicts_reference_only_existing_ids():
    raw = json.loads((ROOT / "data" / "myths.json").read_text(encoding="utf-8"))
    valid_ids = set(default_lawset().entries) | set(default_refset().patterns)
    for m in raw.get("myths", []):
        assert m.get("review_required") is True
        assert m.get("verified_as_of")
        assert m.get("caveat")
        for eid in m.get("entry_ids", []):
            assert eid in valid_ids, f"Unknown entry_id {eid} in {m['id']}"


@pytest.mark.unit
def test_no_amount_or_rule_not_in_law_set():
    raw = json.loads((ROOT / "data" / "myths.json").read_text(encoding="utf-8"))
    law = default_lawset().entries
    for m in raw.get("myths", []):
        nums = re.findall(r"\d+(?:,\d+)*", m["verdict_text"])
        combined_law_text = " ".join(
            f"{law[eid].get('rule', '')} {law[eid].get('notes', '')}"
            for eid in m.get("entry_ids", [])
            if eid in law
        )
        for num in nums:
            assert num in combined_law_text, (
                f"Number {num!r} in {m['id']} verdict_text not found in cited law entries {m['entry_ids']}"
            )


@pytest.mark.unit
def test_deposit_cap_myth_returns_no_cap_found_verdict():
    app = create_app(FakeLLM(responder), FakeTranslator())
    with TestClient(app) as client:
        r = client.post("/api/myths/check", json={"claim": "Karnataka made a 2 month deposit cap in 2026"})
        assert r.status_code == 200
        data = r.json()
        assert data["matched"] is True
        assert "not found" in data["verdict_text"].lower() or "no provision" in data["verdict_text"].lower()
        cite_ids = {c["id"] for c in data["citations"]}
        assert {"KRA-GAP-DEPOSIT", "MTA-11-1"} <= cite_ids


@pytest.mark.unit
def test_ask_uses_myth_file():
    from pipeline.ask import ask

    rep = analyse(
        SAMPLE_TEXT,
        Answers(area="bengaluru", completion_year=2019),
        FakeLLM(responder),
        current_year=2026,
    )
    ans = ask(rep, "The law says the deposit must come back in 30 days, right?", FakeLLM(responder))
    assert ans.false_premise
    assert "30" in ans.answer or "30-day" in ans.answer
    # Also verify Heard it somewhere cards appear on report
    assert len(rep.myths) >= 1


@pytest.mark.unit
def test_unmatched_claim_falls_back_to_ask():
    def _ask_aware_responder(prompt_id, user):
        if prompt_id == "ask":
            return {
                "answer": "Clause 6 states the Lessee must repaint at their own cost.",
                "answerable": True,
                "false_premise": None,
                "evidence": ["get the entire premises repainted at his own cost"],
                "citations": ["TPA-108m"],
            }
        return responder(prompt_id, user)

    app = create_app(FakeLLM(_ask_aware_responder), FakeTranslator())
    with TestClient(app) as client:
        res = client.post("/api/analyze", data={"text": SAMPLE_TEXT, "area": "bengaluru", "completion_year": "2019"})
        job_id = res.json()["job_id"]
        import time
        for _ in range(50):
            if client.get(f"/api/jobs/{job_id}").json()["status"] == "done":
                break
            time.sleep(0.05)
        r = client.post(
            "/api/myths/check",
            json={"claim": "Who pays for repainting at the time of vacating?", "job_id": job_id},
        )
        assert r.status_code == 200
        data = r.json()
        assert data["matched"] is False
        assert data["fallback_ask"] is not None
        assert data["fallback_ask"]["answer"]
