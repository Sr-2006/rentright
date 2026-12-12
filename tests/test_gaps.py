"""Tests for WP-21 gaps detector (`data/gaps.json` and `pipeline/gaps.py`)."""
import json
import re
from pathlib import Path

import pytest

from i18n.languages import TRANSLATED
from i18n.translate import FakeTranslator
from pipeline.lawset import default_lawset, default_refset
from pipeline.llm.fake import FakeLLM
from pipeline.llm.ollama import OllamaClient
from pipeline.run import Answers, analyse
from pipeline.splitter import split
from tests.fixtures.sample_llm import responder

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_TEXT = (ROOT / "tests" / "fixtures" / "sample_agreement.txt").read_text(encoding="utf-8")

POSITIVE_CLAUSES = {
    "GAP-REFUND-TIMELINE": "The security deposit shall be refunded within 15 days of handing back the keys.",
    "GAP-DEDUCTIONS-ITEMISED": "Deductions from the deposit shall be mutually agreed and supported by an itemised list with bills.",
    "GAP-INVENTORY": "Both parties shall sign a move-in condition record and inventory checklist with photographs at handover.",
    "GAP-UTILITIES": "The Lessee shall pay electricity, water, gas and internet by meter reading; Lessor pays apartment association maintenance charges.",
    "GAP-RENT-INCREASE-CAP": "Annual rent escalation on renewal shall be capped at a maximum of 5% over the previous rent.",
    "GAP-ENTRY-NOTICE": "The Lessor may inspect the premises only during daytime after giving at least 24 hours prior written notice.",
    "GAP-REPAIR-TIMELINE": "Urgent structural or plumbing repairs shall be attended to by the Lessor within 7 days of written intimation.",
    "GAP-SALE-OF-PROPERTY": "If the landlord sells the premises during the term, this tenancy continues on the same terms with the new owner.",
    "GAP-REPLACEMENT-TENANT": "If the Lessee vacates early, the Lessee may propose a suitable replacement tenant, not to be unreasonably refused.",
    "GAP-RENT-RECEIPTS": "Rent shall be paid by bank transfer (UPI/NEFT) by the 5th of each month and the Lessor shall issue monthly rent receipts.",
    "GAP-SUBLET-GUESTS": "The Lessee shall not sub-let the premises; overnight guests and family visitors staying up to 14 days are permitted.",
    "GAP-STAMP-REGISTRATION": "Stamp duty and registration charges shall be borne equally and this agreement shall be registered at the Sub-Registrar office.",
    "GAP-POLICE-ID-RETURN": "Police verification shall be completed online and all self-attested ID copies shall be returned or destroyed at exit.",
    "GAP-EXIT-PAINTING-CLEANING": "Normal wear and tear is excluded; painting or professional cleaning at exit applies only to actual documented damage with receipts.",
    "GAP-NOTICE-ADDRESS": "All notices must be in writing sent by email and registered post to the postal and email addresses listed in this agreement.",
    "GAP-DISPUTE-FORUM": "All disputes arising from this agreement shall be subject to the exclusive jurisdiction of the civil courts at Bengaluru.",
    "GAP-FURNITURE-PARKING": "One covered car parking slot (#12) and the fittings, ceiling fans, geyser, wardrobe and appliances listed in Annexure A are included.",
}


@pytest.mark.unit
def test_gaps_data_schema_and_count():
    raw = json.loads((ROOT / "data" / "gaps.json").read_text(encoding="utf-8"))
    gaps = raw.get("gaps", [])
    assert len(gaps) == 17
    for g in gaps:
        assert g.get("review_required") is True
        assert g.get("drafted_by") == "assistant"
        assert g.get("id", "").startswith("GAP-")
        assert g.get("why_it_matters")
        assert g.get("ask")
        assert isinstance(g.get("detect"), dict)


@pytest.mark.unit
def test_sample_agreement_expected_gaps():
    from pipeline.gaps import detect_gaps

    res = detect_gaps(split(SAMPLE_TEXT))
    shown_ids = {g.id for g in res.shown}
    for required_id in (
        "GAP-REFUND-TIMELINE",
        "GAP-INVENTORY",
        "GAP-UTILITIES",
        "GAP-RENT-INCREASE-CAP",
        "GAP-REPLACEMENT-TENANT",
    ):
        assert required_id in shown_ids
    assert "Pages may be missing if you did not add them all." in res.missing_pages_note


@pytest.mark.unit
def test_covered_topic_not_reported():
    from pipeline.gaps import detect_gaps

    raw = json.loads((ROOT / "data" / "gaps.json").read_text(encoding="utf-8"))
    for g in raw["gaps"]:
        gid = g["id"]
        assert gid in POSITIVE_CLAUSES, f"Missing positive test clause for {gid}"
        clauses = split(f"1. {POSITIVE_CLAUSES[gid]}")
        res = detect_gaps(clauses)
        match = next(item for item in res.all_items if item.id == gid)
        assert match.status == "covered", f"{gid} expected covered, got {match.status}"
        assert gid not in {s.id for s in res.shown}


@pytest.mark.unit
def test_partial_refund_without_days():
    from pipeline.gaps import detect_gaps

    txt = "1. The security deposit of Rs 50,000 shall be refunded when the tenant vacates the flat."
    res = detect_gaps(split(txt))
    item = next(g for g in res.all_items if g.id == "GAP-REFUND-TIMELINE")
    assert item.status == "partial"
    assert item in res.shown


@pytest.mark.unit
def test_no_forbidden_words_in_gap_text():
    from pipeline.gaps import HEADING, MISSING_PAGES_NOTE, detect_gaps

    forbidden = re.compile(r"\b(illegal|unlawful|void|must\s+by\s+law|the\s+agreement\s+must)\b", re.IGNORECASE)
    res = detect_gaps(split("1. Monthly rent is Rs 10,000."))
    assert not forbidden.search(HEADING)
    assert not forbidden.search(MISSING_PAGES_NOTE)
    for g in res.all_items:
        for field in (g.title, g.why_it_matters, g.ask, g.status_note):
            assert not forbidden.search(field), f"Forbidden wording in {g.id}: {field}"


@pytest.mark.unit
def test_see_also_ids_exist():
    raw = json.loads((ROOT / "data" / "gaps.json").read_text(encoding="utf-8"))
    valid_ids = set(default_lawset().entries) | set(default_refset().patterns)
    for g in raw["gaps"]:
        for sa in g.get("see_also", []):
            assert sa in valid_ids, f"Unknown see_also id {sa} in {g['id']}"


@pytest.mark.resilience
def test_gaps_run_with_model_down():
    dead_llm = OllamaClient("qwen-test", "http://127.0.0.1:9", timeout_s=0.5)
    rep = analyse(
        SAMPLE_TEXT,
        Answers(area="bengaluru", completion_year=2019),
        dead_llm,
        FakeTranslator(),
        "en",
        current_year=2026,
    )
    assert rep.mode == "degraded"
    assert len(rep.gaps) >= 5
    assert rep.summary.gaps_count == len(rep.gaps)
    assert rep.gaps_heading == "Not addressed in the text we read"
    assert "Pages may be missing" in (rep.gaps_note or "")


@pytest.mark.unit
def test_gaps_survive_translation_tokens():
    tr = FakeTranslator()
    rep = analyse(
        SAMPLE_TEXT,
        Answers(area="bengaluru", completion_year=2019),
        FakeLLM(responder),
        tr,
        "en",
        current_year=2026,
    )
    for code in TRANSLATED:
        out = tr.translate_report(rep, code)
        assert len(out.gaps) == len(rep.gaps)
        for orig, loc in zip(rep.gaps, out.gaps, strict=True):
            assert loc.id == orig.id
            assert [c.id for c in loc.see_also] == [c.id for c in orig.see_also]
            assert loc.why_it_matters != orig.why_it_matters
            assert loc.ask != orig.ask


@pytest.mark.unit
def test_negative_controls():
    from pipeline.gaps import detect_gaps

    full_model_agreement = "\n".join(f"{i}. {text}" for i, text in enumerate(POSITIVE_CLAUSES.values(), 1))
    res = detect_gaps(split(full_model_agreement))
    not_found = [g for g in res.all_items if g.status == "not_found"]
    assert not_found == [], f"Unexpected not_found items: {[g.id for g in not_found]}"
    assert res.shown == []
