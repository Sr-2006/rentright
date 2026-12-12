"""Tests for WP-16 facts editing without LLM calls & priority ranking."""
import time
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from api.main import create_app
from i18n.translate import FakeTranslator
from pipeline.llm.fake import FakeLLM
from tests.fixtures.sample_llm import responder

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_TEXT = (ROOT / "tests" / "fixtures" / "sample_agreement.txt").read_text(encoding="utf-8")


def _wait_done(client, job_id: str) -> None:
    for _ in range(80):
        st = client.get(f"/api/jobs/{job_id}").json()
        if st["status"] == "done":
            return
        time.sleep(0.05)
    raise AssertionError("Job did not finish")


@pytest.mark.api
def test_edit_rent_recomputes_deposit_rule_without_model_call():
    # Misread rent as 2500 on first extraction (with 1,00,000 deposit = 40x <= 60x), then corrected to 25000
    text_with_2500 = SAMPLE_TEXT.replace("25,000/-", "2,500/-").replace("2,50,000/-", "1,00,000/-")

    def _low_rent_responder(prompt_id, user):
        out = responder(prompt_id, user)
        if prompt_id == "extract_terms":
            out = {**out, "monthly_rent": 2500, "deposit": 100000}
        return out

    llm = FakeLLM(_low_rent_responder)
    app = create_app(llm, FakeTranslator())
    with TestClient(app) as client:
        r = client.post(
            "/api/analyze",
            data={"text": text_with_2500, "area": "bengaluru", "year": "2019", "use": "residential"},
        )
        assert r.status_code == 202
        job_id = r.json()["job_id"]
        _wait_done(client, job_id)
        rep1 = client.get(f"/api/reports/{job_id}").json()["report"]
        assert rep1["key_facts"]["monthly_rent"] == 2500
        assert rep1["key_facts"]["deposit_months"] == 40.0
        llm_flags_before = [f["message"] for c in rep1["clauses"] for f in c["flags"] if f["source"] == "llm"]
        calls_before = llm.calls

        # Correct rent from 2500 -> 25000: NO model call allowed
        r2 = client.post(f"/api/reports/{job_id}/facts", json={"monthly_rent": 25000})
        assert r2.status_code == 200
        assert llm.calls == calls_before
        rep2 = r2.json()["report"]
        assert rep2["key_facts"]["monthly_rent"] == 25000
        assert rep2["key_facts"]["deposit_months"] == 4.0
        # Money view recomputed cleanly
        cash = next(m for m in rep2["money"] if m["key"] == "cash_before_move_in")
        assert cash["amount"] == 125000
        # LLM flags preserved untouched
        llm_flags_after = [f["message"] for c in rep2["clauses"] for f in c["flags"] if f["source"] == "llm"]
        assert llm_flags_after == llm_flags_before


@pytest.mark.api
def test_edit_validates_ranges_and_types():
    app = create_app(FakeLLM(responder), FakeTranslator())
    with TestClient(app) as client:
        r = client.post("/api/analyze", data={"text": SAMPLE_TEXT, "area": "bengaluru", "year": "2019"})
        job_id = r.json()["job_id"]
        _wait_done(client, job_id)
        for bad_payload, expected_field in [
            ({"monthly_rent": -100}, "monthly_rent"),
            ({"monthly_rent": "not-a-number"}, "monthly_rent"),
            ({"escalation_pct": 200}, "escalation_pct"),
            ({"lock_in_months": 500}, "lock_in_months"),
            ({"start_date": "99-99-9999"}, "start_date"),
        ]:
            resp = client.post(f"/api/reports/{job_id}/facts", json=bad_payload)
            assert resp.status_code == 422, f"{bad_payload} returned {resp.status_code}"
            err = resp.json()["error"]
            assert err["field"] == expected_field


@pytest.mark.api
def test_edited_marker_and_audit_list():
    app = create_app(FakeLLM(responder), FakeTranslator())
    with TestClient(app) as client:
        r = client.post("/api/analyze", data={"text": SAMPLE_TEXT, "area": "bengaluru", "year": "2019"})
        job_id = r.json()["job_id"]
        _wait_done(client, job_id)
        resp = client.post(f"/api/reports/{job_id}/facts", json={"monthly_rent": 30000})
        assert resp.status_code == 200
        rep = resp.json()["report"]
        assert any(
            it["field"] == "monthly_rent" and it["old_value"] == 25000.0 and it["new_value"] == 30000.0
            for it in rep["edited_facts"]
        )
        sheet = client.get(f"/api/reports/{job_id}/share").text
        assert "edited by you" in sheet.lower()


@pytest.mark.unit
def test_priority_order_is_deterministic_and_stable():
    from pipeline.report import ClauseOut, Explanation, FlagOut, PriorityItem, build_priorities

    def _flag(label: str, sev: int, eid: str, stake: float | None, msg: str) -> FlagOut:
        from pipeline.report import Citation
        return FlagOut(
            label=label,
            label_text=label,
            severity=sev,
            source="rule",
            message=msg,
            citations=[Citation(id=eid, kind="law", title=eid)],
            explanation=Explanation(what_it_says="w", why_it_matters="y", ask="Ask?"),
            money_at_stake=stake,
        )

    clauses = [
        ClauseOut(index=1, number="1", kind="clause", category="other", text="t1", start=0, end=2, status="noting",
                  flags=[_flag("DEPARTS_FROM_BENCHMARK", 1, "MTA-11-1", 500000, "Big benchmark")]),
        ClauseOut(index=2, number="2", kind="clause", category="other", text="t2", start=3, end=5, status="attention",
                  flags=[_flag("CONFLICTS_WITH_BINDING_LAW", 3, "CA-74", 10000, "Conflict small")]),
        ClauseOut(index=3, number="3", kind="clause", category="other", text="t3", start=6, end=8, status="attention",
                  flags=[_flag("CONFLICTS_WITH_BINDING_LAW", 3, "KRA-49", 80000, "Conflict big")]),
        ClauseOut(index=4, number="4", kind="clause", category="other", text="t4", start=9, end=11, status="attention",
                  flags=[_flag("ONE_SIDED_VS_REFERENCE", 2, "REF-LIABILITY-WAIVER", 90000, "One sided")]),
    ]
    p1: list[PriorityItem] = build_priorities(clauses, [])
    p2: list[PriorityItem] = build_priorities(clauses, [])
    assert p1 == p2
    assert len(p1) == 3
    # Order: severity 3 big stake (clause 3), severity 3 small stake (clause 2), severity 2 (clause 4)
    assert [x.clause_index for x in p1] == [3, 2, 4]
