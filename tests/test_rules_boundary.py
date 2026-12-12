"""Tests for WP-13 boundary notes (12m, 11m+renewal) and lawyer review sheet (`docs/LAWYER_REVIEW.md`)."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.mark.unit
def test_12_months_no_flag_but_gap_note():
    from pipeline.llm import get_client
    from pipeline.models import GateStatus, Terms
    from pipeline.rules import registration
    from pipeline.run import Answers, analyse

    assert registration(Terms(term_months=12, registered=False), GateStatus.DOES_NOT_APPLY) == []

    txt = (
        "RENTAL AGREEMENT between Landlord and Tenant.\n\n"
        "1. The tenancy shall be for a period of 12 months from 01 June 2026. This agreement is unregistered.\n\n"
        "2. Monthly rent is Rs. 20,000/- and refundable security deposit is Rs. 40,000/-."
    )
    rep = analyse(txt, Answers(area="bengaluru", completion_year=2020), get_client("fake"))
    reg_flags = [f for c in rep.clauses for f in c.flags if any(ci.id == "TPA-107" for ci in f.citations)]
    assert reg_flags == []
    gap_texts = " ".join(g.status_note + " " + g.ask + " " + g.title for g in rep.gaps)
    assert "12 months" in gap_texts or "11 months" in gap_texts
    assert "conflict" not in gap_texts.lower()


@pytest.mark.unit
def test_13_months_unregistered_flags():
    from pipeline.models import GateStatus, Terms
    from pipeline.rules import registration

    flags = registration(Terms(term_months=13, registered=False), GateStatus.DOES_NOT_APPLY)
    assert len(flags) == 1
    assert "TPA-107" in flags[0].entry_ids


@pytest.mark.unit
def test_11_months_clean():
    from pipeline.gaps import detect_boundary_gap
    from pipeline.models import GateStatus, Terms
    from pipeline.rules import registration

    assert registration(Terms(term_months=11, registered=False), GateStatus.DOES_NOT_APPLY) == []
    assert detect_boundary_gap(Terms(term_months=11, renewal="not_mentioned")) is None

    # 11 months with automatic renewal running past a year triggers boundary gap note
    g_ren = detect_boundary_gap(Terms(term_months=11, renewal="automatic"))
    assert g_ren is not None
    assert "12 months" in g_ren.status_note


@pytest.mark.unit
def test_lawyer_review_doc_lists_all_review_required_ids():
    from pipeline.lawset import default_lawset

    doc_p = ROOT / "docs" / "LAWYER_REVIEW.md"
    assert doc_p.exists(), "docs/LAWYER_REVIEW.md must exist"
    txt = doc_p.read_text(encoding="utf-8")
    ls = default_lawset()
    for eid, entry in ls.entries.items():
        if entry.get("review_required"):
            assert eid in txt, f"Missing review_required entry {eid} in docs/LAWYER_REVIEW.md"
    assert "12-month" in txt or "12 months" in txt
    assert "leave-and-licence" in txt.lower()
    assert "CA-74" in txt
