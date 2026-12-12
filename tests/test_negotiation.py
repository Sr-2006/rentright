"""Tests for WP-24 Negotiation kit: templates, wording rules, placeholders, and message builder."""
import json
import re
from pathlib import Path

from starlette.testclient import TestClient

from api.main import create_app
from i18n.translate import FakeTranslator
from pipeline.llm import get_client
from pipeline.print_report import build_print_report
from pipeline.run import Answers, analyse

ROOT = Path(__file__).resolve().parent.parent
NEG_PATH = ROOT / "data" / "negotiation_templates.json"
LAW_PATH = ROOT / "data" / "legal_reference_set.json"
REF_PATH = ROOT / "data" / "reference_patterns.json"
GAPS_PATH = ROOT / "data" / "gaps.json"

FORBIDDEN_RE = re.compile(
    r"\b(illegal|unlawful|void|notice under|legal notice|demand|sue|lawsuit|prosecute|court action|police complaint|threat)\b",
    re.IGNORECASE,
)


def _all_known_ids() -> tuple[set[str], set[str], set[str]]:
    law_ids = {e["id"] for e in json.loads(LAW_PATH.read_text(encoding="utf-8"))["entries"]}
    ref_ids = {p["id"] for p in json.loads(REF_PATH.read_text(encoding="utf-8"))["patterns"]}
    gap_ids = {g["id"] for g in json.loads(GAPS_PATH.read_text(encoding="utf-8"))["gaps"]}
    return law_ids, ref_ids, gap_ids


def test_every_flag_and_gap_id_has_a_template():
    assert NEG_PATH.exists(), "data/negotiation_templates.json missing"
    raw = json.loads(NEG_PATH.read_text(encoding="utf-8"))
    templates = raw.get("templates", {})
    law_ids, ref_ids, gap_ids = _all_known_ids()
    rule_ids = {"DEPOSIT", "REGISTRATION", "NOTICE", "LATE-FEE", "BROKERAGE", "REPAIR-SPLIT", "HOLDOVER", "STAMP-DUTY"}

    for eid in (law_ids | ref_ids | gap_ids | rule_ids):
        assert eid in templates, f"Missing negotiation template for {eid}"
        tpl = templates[eid]
        assert tpl.get("review_required") is True
        assert tpl.get("drafted_by") == "assistant"
        assert tpl.get("tag") == "draft wording"
        for field in ("ask_polite", "ask_firm", "suggested_clause", "fallback", "reason_line"):
            assert tpl.get(field), f"{eid}: missing {field}"


def test_no_forbidden_words():
    raw = json.loads(NEG_PATH.read_text(encoding="utf-8"))
    for tid, tpl in raw["templates"].items():
        combined = " ".join(
            str(tpl.get(k, ""))
            for k in ("ask_polite", "ask_firm", "suggested_clause", "fallback", "reason_line")
        )
        m = FORBIDDEN_RE.search(combined)
        assert not m, f"Template {tid} contains forbidden word/phrase: {m.group(0)!r}"


def _run_sample(tr=None):
    return analyse(
        (ROOT / "eval" / "data" / "sample-001.txt").read_text(encoding="utf-8"),
        answers=Answers(area="bengaluru", completion_year=2020, use="residential", monthly_rent=25000),
        llm=get_client("fake"),
        translator=tr or FakeTranslator(),
    )


def test_placeholders_unfilled_and_bracketed():
    from pipeline.negotiation import build_negotiation_kit

    rep = _run_sample()
    kit = build_negotiation_kit(rep)
    assert len(kit) >= 3
    all_tpls = " ".join(
        f"{item.ask_polite} {item.ask_firm} {item.suggested_clause}" for item in kit
    )
    tokens = re.findall(r"\[[A-Z0-9_]+\]", all_tpls)
    assert len(tokens) >= 1, "Expected bracketed placeholders such as [N] or [DAYS] left unfilled"
    assert all(item.review_required is True and item.tag == "draft wording" for item in kit)


def test_no_rupee_amounts_for_stamp_duty():
    raw = json.loads(NEG_PATH.read_text(encoding="utf-8"))["templates"]
    for key in ("STAMP-DUTY", "GAP-STAMP-REGISTRATION", "RA-17-49", "TPA-107"):
        tpl = raw[key]
        combined = " ".join(str(tpl.get(k, "")) for k in ("ask_polite", "ask_firm", "suggested_clause", "fallback", "reason_line"))
        assert not re.search(r"(?:Rs\.?|INR|₹)\s*\d+", combined, re.IGNORECASE), f"{key} must not state a rupee amount"
    stamp_tpl = raw["STAMP-DUTY"]
    assert "Please confirm the stamp value and whether the agreement will be registered" in stamp_tpl["ask_polite"]


def test_templates_cite_only_existing_ids():
    law_ids, ref_ids, _ = _all_known_ids()
    valid_citations = law_ids | ref_ids
    raw = json.loads(NEG_PATH.read_text(encoding="utf-8"))["templates"]
    for tid, tpl in raw.items():
        for cid in tpl.get("see_also", []):
            assert cid in valid_citations, f"{tid} cites unknown id {cid}"


def test_compile_message_in_hi_and_kn_keeps_tokens():
    from pipeline.negotiation import compile_request_message

    rep = _run_sample()
    selected = [item.id for item in rep.negotiation[:3]]
    assert len(selected) == 3
    tr = FakeTranslator()
    for lang in ("hi", "kn"):
        res = compile_request_message(rep, selected_ids=selected, tone="polite", lang=lang, translator=tr)
        assert res["english"].endswith("This is a request, not a legal requirement.")
        assert "[N]" in res["english"] or "[DAYS]" in res["english"] or "[AMOUNT]" in res["english"]
        for tok in re.findall(r"\[[A-Z0-9_]+\]", res["english"]):
            assert tok in res["translated"], f"Token {tok} lost in {lang} translation"


def test_message_ends_with_request_not_requirement_line():
    from pipeline.negotiation import compile_request_message

    rep = _run_sample()
    selected = [item.id for item in rep.negotiation[:3]]
    msg = compile_request_message(rep, selected_ids=selected, tone="firm", lang="en")
    assert msg["english"].strip().endswith("This is a request, not a legal requirement.")
    html_out = build_print_report(rep)
    assert "This is a request, not a legal requirement." in html_out

    # API test for compile endpoint
    import time

    client = TestClient(create_app(llm=get_client("fake"), translator=FakeTranslator()))
    job_resp = client.post("/api/analyze", data={"text": (ROOT / "eval" / "data" / "sample-001.txt").read_text(encoding="utf-8")})
    assert job_resp.status_code == 202
    jid = job_resp.json()["job_id"]
    for _ in range(50):
        st = client.get(f"/api/jobs/{jid}").json()
        if st.get("status") == "done":
            break
        time.sleep(0.05)
    neg_resp = client.post(f"/api/reports/{jid}/negotiate", json={"item_ids": selected, "tone": "polite", "lang": "kn"})
    assert neg_resp.status_code == 200
    assert neg_resp.json()["english"].endswith("This is a request, not a legal requirement.")
