"""Tests for WP-28 agreement comparison (`pipeline/compare.py` and POST /api/compare)."""
import time
from pathlib import Path

from starlette.testclient import TestClient

from api.main import create_app
from i18n.translate import FakeTranslator
from pipeline.llm import get_client
from pipeline.run import Answers, analyse

ROOT = Path(__file__).resolve().parent.parent

OLD_TEXT = """SYNTHETIC TEST AGREEMENT

1. The tenancy shall be for a period of 11 months commencing from 1st June 2025.

2. The Lessee shall pay a monthly rent of Rs. 20,000/- per month.

3. The Lessee has paid a security deposit of Rs. 1,00,000/-.

4. Either party may terminate the agreement by giving 30 days written notice.
"""

NEW_TEXT = """SYNTHETIC TEST AGREEMENT

1. The tenancy shall be for a period of 11 months commencing from 1st June 2026.

2. The Lessee shall pay a monthly rent of Rs. 22,000/- per month, with 10% annual escalation.

3. The Lessee has paid a security deposit of Rs. 1,50,000/-.

5. The Lessor may enter and inspect the premises at any time without any prior notice.
"""


def test_fact_diff_percentages():
    from pipeline.compare import compare_reports

    llm = get_client("fake")
    old_rep = analyse(OLD_TEXT, Answers(area="bengaluru", completion_year=2020, monthly_rent=20000), llm)
    new_rep = analyse(NEW_TEXT, Answers(area="bengaluru", completion_year=2020, monthly_rent=22000), llm)

    diff = compare_reports(old_rep, new_rep)
    by_field = {f["field"]: f for f in diff["fact_diffs"]}
    assert by_field["monthly_rent"]["old"] == 20000
    assert by_field["monthly_rent"]["new"] == 22000
    assert by_field["monthly_rent"]["pct_change"] == 10.0
    assert by_field["deposit"]["old"] == 100000
    assert by_field["deposit"]["new"] == 150000
    assert by_field["deposit"]["pct_change"] == 50.0


def test_new_and_removed_clauses():
    from pipeline.compare import compare_reports

    llm = get_client("fake")
    old_rep = analyse(OLD_TEXT, Answers(area="bengaluru", completion_year=2020, monthly_rent=20000), llm)
    new_rep = analyse(NEW_TEXT, Answers(area="bengaluru", completion_year=2020, monthly_rent=22000), llm)

    diff = compare_reports(old_rep, new_rep)
    assert any("without any prior notice" in c["text"].lower() for c in diff["added_clauses"])
    assert any("30 days written notice" in c["text"].lower() for c in diff["removed_clauses"])
    assert any("10% annual escalation" in c["new_text"].lower() for c in diff["reworded_clauses"])
    assert any("MTA-17" in f["entry_ids"] for f in diff["new_flags"])


def test_identical_agreements_show_no_changes():
    from pipeline.compare import compare_reports

    llm = get_client("fake")
    r1 = analyse(OLD_TEXT, Answers(area="bengaluru", completion_year=2020, monthly_rent=20000), llm)
    r2 = analyse(OLD_TEXT, Answers(area="bengaluru", completion_year=2020, monthly_rent=20000), llm)

    diff = compare_reports(r1, r2)
    assert all(not f["changed"] for f in diff["fact_diffs"])
    assert diff["added_clauses"] == []
    assert diff["removed_clauses"] == []
    assert diff["reworded_clauses"] == []
    assert diff["new_flags"] == []

    # Verify API /api/compare endpoint
    client = TestClient(create_app(llm=get_client("fake"), translator=FakeTranslator()))
    j1 = client.post("/api/analyze", data={"text": OLD_TEXT}).json()["job_id"]
    j2 = client.post("/api/analyze", data={"text": NEW_TEXT}).json()["job_id"]
    for jid in (j1, j2):
        for _ in range(50):
            if client.get(f"/api/jobs/{jid}").json().get("status") == "done":
                break
            time.sleep(0.05)
    resp = client.post("/api/compare", json={"old_job_id": j1, "new_job_id": j2})
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["added_clauses"]) >= 1
    assert len(body["new_flags"]) >= 1
