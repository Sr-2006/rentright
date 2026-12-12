"""Degraded mode and deterministic offline_facts tests (L1 / L2 / L6)."""
import json
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from i18n.languages import TRANSLATED
from i18n.translate import FakeTranslator
from pipeline.llm import LLMUnavailable
from pipeline.llm.fake import FakeLLM
from pipeline.llm.ollama import OllamaClient
from pipeline.models import Flag, GateStatus
from pipeline.run import Answers, analyse
from pipeline.splitter import split
from pipeline.validator import validate
from tests.fixtures.sample_llm import responder

ROOT = Path(__file__).resolve().parent.parent
TEXT = (ROOT / "tests" / "fixtures" / "sample_agreement.txt").read_text(encoding="utf-8")


class _MidwayDeadLLM(FakeLLM):
    def __init__(self, fail_after: int = 3):
        super().__init__(responder)
        self.fail_after = fail_after
        self._count = 0

    def generate_json(self, prompt_id, prompt_version, system, user, schema):
        self._count += 1
        if self._count > self.fail_after:
            raise LLMUnavailable("Ollama died mid-run")
        return super().generate_json(prompt_id, prompt_version, system, user, schema)


@pytest.mark.resilience
def test_model_down_still_produces_report():
    dead_llm = OllamaClient("qwen-test", "http://127.0.0.1:9", timeout_s=0.5)
    rep = analyse(TEXT, Answers(area="bengaluru", completion_year=2019), dead_llm, FakeTranslator(), "en", current_year=2026)
    assert rep.mode == "degraded"
    assert rep.degraded_reasons
    assert "numbers, missing items and wording only" in (rep.degraded_banner or "").lower()
    assert rep.key_facts.monthly_rent == 25000
    assert rep.key_facts.deposit == 250000
    assert rep.key_facts.term_months == 11
    assert rep.key_facts.lock_in_months == 6
    assert rep.key_facts.tenant_notice_days == 60
    assert rep.key_facts.landlord_notice_days == 30
    assert rep.gate.status == "does_not_apply"
    # Deterministic rule flags still appear, no LLM or REF- flags
    all_flags = [f for c in rep.clauses for f in c.flags] + rep.agreement_flags
    assert any(ci.id == "MTA-11-1" for f in all_flags for ci in f.citations)
    assert not any(f.source == "llm" for f in all_flags)
    assert not any(ci.id.startswith("REF-") for f in all_flags for ci in f.citations)


@pytest.mark.resilience
def test_model_dies_midway_keeps_completed_work():
    # Allow categorise (3 batches) + extract (1 call) + 6 judge calls (through clause 6), then die
    mid_llm = _MidwayDeadLLM(fail_after=10)
    rep = analyse(TEXT, Answers(area="bengaluru", completion_year=2019), mid_llm, FakeTranslator(), "en", current_year=2026)
    assert rep.mode == "degraded"
    assert rep.degraded_reasons
    # Rule flags and already-completed LLM flags before failure are preserved
    all_flags = [f for c in rep.clauses for f in c.flags]
    assert any(ci.id == "MTA-11-1" for f in all_flags for ci in f.citations)
    assert any(ci.id == "TPA-108m" for f in all_flags for ci in f.citations)


OFFLINE_GOLDEN = [
    ("1. Monthly rent is Rs. 25,000/- per month.", "monthly_rent", 25000),
    ("1. Monthly rent of Rs 18,500 payable monthly.", "monthly_rent", 18500),
    ("1. The rent shall be INR 32,000 per month.", "monthly_rent", 32000),
    ("1. Monthly rent shall be 25k every month.", "monthly_rent", 25000),
    ("1. Monthly rent is ₹40,000.", "monthly_rent", 40000),
    ("1. Rent is Rupees Twenty Five Thousand only per month.", "monthly_rent", 25000),
    ("2. Security deposit of Rs. 2,50,000/- is paid.", "deposit", 250000),
    ("2. Advance deposit of 2.5 lakhs paid.", "deposit", 250000),
    ("2. Security deposit of 2.5 lakh rupees.", "deposit", 250000),
    ("2. Security deposit of Rupees Two Lakh Fifty Thousand only.", "deposit", 250000),
    ("2. Interest-free deposit of Rs 1,50,000.", "deposit", 150000),
    ("2. 10 months advance deposit with rent Rs. 15,000/-.", "deposit", 150000),
    ("3. Tenancy term is 11 months.", "term_months", 11),
    ("3. Lease period shall be 24 (twenty four) months.", "term_months", 24),
    ("3. Lease for a period of one year.", "term_months", 12),
    ("3. Term of two years from start date.", "term_months", 24),
    ("4. Lock-in period of 6 months.", "lock_in_months", 6),
    ("4. Lock in period shall be three months.", "lock_in_months", 3),
    ("5. Lessee shall give two months' notice. Lessor may give one month's notice.", "tenant_notice_days", 60),
    ("5. Lessee shall give two months' notice. Lessor may give one month's notice.", "landlord_notice_days", 30),
    ("5. Tenant notice is 45 days. Landlord notice is 30 days.", "tenant_notice_days", 45),
    ("5. Tenant notice is 45 days. Landlord notice is 30 days.", "landlord_notice_days", 30),
    ("6. Rent escalation of 5% yearly on renewal.", "escalation_pct", 5),
    ("6. Annual increase of 10 percent every 12 months.", "escalation_pct", 10),
    ("7. Late fee of 2% per month for delayed rent.", "late_fee_annual_pct", 24),
    ("7. Late payment interest at 12% per annum.", "late_fee_annual_pct", 12),
    ("8. Brokerage of Rs. 15,000/- paid to agent.", "brokerage", 15000),
    ("9. Overstaying tenant shall pay twice the monthly rent.", "holdover_rent_multiple", 2),
    ("9. Holding over attracts 3x monthly rent.", "holdover_rent_multiple", 3),
    ("10. Commencing from 1st June 2026.", "start_date", "2026-06-01"),
]


@pytest.mark.unit
@pytest.mark.parametrize(("clause_text", "field_name", "expected"), OFFLINE_GOLDEN)
def test_offline_facts_golden(clause_text, field_name, expected):
    from pipeline.offline_facts import extract_offline_facts
    assert len(OFFLINE_GOLDEN) >= 30
    clauses = split(clause_text)
    facts = extract_offline_facts(clauses)
    assert getattr(facts.terms, field_name) == expected


@pytest.mark.property
@given(rent=st.integers(min_value=1000, max_value=200000))
@settings(max_examples=50)
def test_offline_fact_must_appear_in_text(rent):
    from pipeline.offline_facts import extract_offline_facts
    txt = f"1. Monthly rent is Rs. {rent:,}/- payable on time."
    facts = extract_offline_facts(split(txt))
    assert facts.terms.monthly_rent == rent
    assert facts.confidence.get("monthly_rent") == "pattern"
    assert facts.raw_matches.get("monthly_rent") in txt


@pytest.mark.unit
def test_degraded_flags_all_pass_validator():
    dead_llm = OllamaClient("qwen-test", "http://127.0.0.1:9", timeout_s=0.5)
    rep = analyse(TEXT, Answers(area="bengaluru", completion_year=2019), dead_llm, FakeTranslator(), "en", current_year=2026)
    gate_st = GateStatus(rep.gate.status)
    for c in rep.clauses:
        for f in c.flags:
            v = validate(Flag(f.label, [ci.id for ci in f.citations], f.message, None), gate_st)
            assert v.ok, v.errors


@pytest.mark.unit
def test_degraded_banner_text_in_six_languages():
    dead_llm = OllamaClient("qwen-test", "http://127.0.0.1:9", timeout_s=0.5)
    for code in TRANSLATED:
        rep = analyse(TEXT, Answers(area="bengaluru", completion_year=2019),
                      dead_llm, FakeTranslator(), code, current_year=2026)
        assert rep.mode == "degraded"
        assert rep.degraded_banner and rep.degraded_banner != "The explanation model was not available, so this check covers numbers, missing items and wording only."
    for code in ("en", *TRANSLATED):
        ui = json.loads((ROOT / "web" / "i18n" / f"{code}.json").read_text(encoding="utf-8"))
        assert ui.get("check_degraded"), f"Missing check_degraded in {code}.json"


@pytest.mark.unit
def test_cross_check_disagreement_creates_confirm_item():
    class WrongRentLLM(FakeLLM):
        def generate_json(self, prompt_id, prompt_version, system, user, schema):
            out = super().generate_json(prompt_id, prompt_version, system, user, schema)
            if prompt_id == "extract_terms":
                # Model misreads 25,000 vs 250,000 or 25,000 vs 2,500? Use 2,50,000 deposit present in text
                # or test deposit disagreement (text has both 25,000 and 2,50,000!).
                out.deposit = 25000.0
            return out

    rep = analyse(TEXT, Answers(area="bengaluru", completion_year=2019),
                  WrongRentLLM(responder), current_year=2026)
    assert any(it.get("reason") == "model_vs_pattern" and it.get("field") == "deposit" for it in rep.confirm_items)
