"""Gate sweep matrix and rent-conflict tests (L1 / WP-12)."""
import pytest

from pipeline.gate import evaluate
from pipeline.llm.fake import FakeLLM
from pipeline.models import GateInput, GateStatus
from pipeline.run import Answers, analyse
from tests.fixtures.sample_llm import responder
from tests.test_api import TEXT

# 60-row sweep pinning gate behaviour across area, boundary rents, building age, and use (current_year=2026)
GATE_CASES = [
    # bengaluru is always at least uncertain (KRA-2-1) or likely_not / does_not_apply
    ("bengaluru", 3500, 2000, "residential", GateStatus.UNCERTAIN),
    ("bengaluru", 10500, 2000, "residential", GateStatus.UNCERTAIN),
    ("bengaluru", 10501, 2000, "residential", GateStatus.LIKELY_NOT),
    ("bengaluru", 25000, 2000, "residential", GateStatus.LIKELY_NOT),
    ("bengaluru", 3500, 2011, "residential", GateStatus.UNCERTAIN),
    ("bengaluru", 3500, 2012, "residential", GateStatus.DOES_NOT_APPLY),
    ("bengaluru", 10501, 2012, "residential", GateStatus.DOES_NOT_APPLY),
    ("bengaluru", None, 2000, "residential", GateStatus.UNCERTAIN),
    ("bengaluru", 3500, None, "residential", GateStatus.UNCERTAIN),
    ("bengaluru", 3500, 2000, "commercial", GateStatus.DOES_NOT_APPLY),
    ("bengaluru", 3500, 2000, "other_non_residential", GateStatus.DOES_NOT_APPLY),
    ("bengaluru", 10501, None, "residential", GateStatus.LIKELY_NOT),
    # other_corporation (Part A ceiling = 3500, 3x = 10500)
    ("other_corporation", 2000, 2000, "residential", GateStatus.UNCERTAIN),
    ("other_corporation", 3500, 2000, "residential", GateStatus.UNCERTAIN),
    ("other_corporation", 10500, 2000, "residential", GateStatus.UNCERTAIN),
    ("other_corporation", 10501, 2000, "residential", GateStatus.LIKELY_NOT),
    ("other_corporation", 15000, 2000, "residential", GateStatus.LIKELY_NOT),
    ("other_corporation", 45000, 2000, "residential", GateStatus.LIKELY_NOT),
    ("other_corporation", 3500, 2011, "residential", GateStatus.UNCERTAIN),
    ("other_corporation", 3500, 2012, "residential", GateStatus.DOES_NOT_APPLY),
    ("other_corporation", 10500, 2012, "residential", GateStatus.DOES_NOT_APPLY),
    ("other_corporation", 10501, 2011, "residential", GateStatus.LIKELY_NOT),
    ("other_corporation", 10501, None, "residential", GateStatus.LIKELY_NOT),
    ("other_corporation", None, 2000, "residential", GateStatus.UNCERTAIN),
    ("other_corporation", None, 2012, "residential", GateStatus.DOES_NOT_APPLY),
    ("other_corporation", 3500, None, "residential", GateStatus.UNCERTAIN),
    ("other_corporation", 3500, 2000, "commercial", GateStatus.DOES_NOT_APPLY),
    ("other_corporation", 10501, 2000, "commercial", GateStatus.DOES_NOT_APPLY),
    # city_municipal_council (other ceiling = 2000, 3x = 6000)
    ("city_municipal_council", 1500, 2000, "residential", GateStatus.UNCERTAIN),
    ("city_municipal_council", 2000, 2000, "residential", GateStatus.UNCERTAIN),
    ("city_municipal_council", 6000, 2000, "residential", GateStatus.UNCERTAIN),
    ("city_municipal_council", 6001, 2000, "residential", GateStatus.LIKELY_NOT),
    ("city_municipal_council", 8000, 2000, "residential", GateStatus.LIKELY_NOT),
    ("city_municipal_council", 15000, 2000, "residential", GateStatus.LIKELY_NOT),
    ("city_municipal_council", 2000, 2011, "residential", GateStatus.UNCERTAIN),
    ("city_municipal_council", 2000, 2012, "residential", GateStatus.DOES_NOT_APPLY),
    ("city_municipal_council", 6000, 2011, "residential", GateStatus.UNCERTAIN),
    ("city_municipal_council", 6000, 2012, "residential", GateStatus.DOES_NOT_APPLY),
    ("city_municipal_council", 6001, 2011, "residential", GateStatus.LIKELY_NOT),
    ("city_municipal_council", 6001, 2012, "residential", GateStatus.DOES_NOT_APPLY),
    ("city_municipal_council", 6001, None, "residential", GateStatus.LIKELY_NOT),
    ("city_municipal_council", None, 2000, "residential", GateStatus.UNCERTAIN),
    ("city_municipal_council", None, 2012, "residential", GateStatus.DOES_NOT_APPLY),
    ("city_municipal_council", 2000, 2000, "commercial", GateStatus.DOES_NOT_APPLY),
    ("city_municipal_council", 2000, 2000, "other_non_residential", GateStatus.DOES_NOT_APPLY),
    # other (always DOES_NOT_APPLY due to KRA-2-1)
    ("other", 1000, 2000, "residential", GateStatus.DOES_NOT_APPLY),
    ("other", 2000, 2000, "residential", GateStatus.DOES_NOT_APPLY),
    ("other", 3500, 2000, "residential", GateStatus.DOES_NOT_APPLY),
    ("other", 6000, 2000, "residential", GateStatus.DOES_NOT_APPLY),
    ("other", 6001, 2000, "residential", GateStatus.DOES_NOT_APPLY),
    ("other", 10500, 2000, "residential", GateStatus.DOES_NOT_APPLY),
    ("other", 10501, 2000, "residential", GateStatus.DOES_NOT_APPLY),
    ("other", 25000, 2000, "residential", GateStatus.DOES_NOT_APPLY),
    ("other", 2000, 2011, "residential", GateStatus.DOES_NOT_APPLY),
    ("other", 2000, 2012, "residential", GateStatus.DOES_NOT_APPLY),
    ("other", None, None, "residential", GateStatus.DOES_NOT_APPLY),
    ("other", 2000, 2000, "commercial", GateStatus.DOES_NOT_APPLY),
    ("other", 2000, 2000, "other_non_residential", GateStatus.DOES_NOT_APPLY),
    ("bengaluru", 2000, 2010, "residential", GateStatus.UNCERTAIN),
    ("other_corporation", 3500, 2010, "residential", GateStatus.UNCERTAIN),
]


@pytest.mark.unit
@pytest.mark.parametrize(("area", "rent", "year", "use", "expected"), GATE_CASES)
def test_gate_table(area, rent, year, use, expected):
    assert len(GATE_CASES) >= 60
    res = evaluate(GateInput(area=area, monthly_rent=rent, completion_year=year, use=use, current_year=2026))
    assert res.status == expected


@pytest.mark.unit
def test_rent_conflict_flagged_over_5_percent():
    # Agreement has 25,000; typed is 30,000 (20% diff -> conflict)
    rep = analyse(TEXT, Answers(area="bengaluru", monthly_rent=30000, completion_year=2019),
                  FakeLLM(responder), current_year=2026)
    assert rep.rent_conflict is not None
    assert rep.rent_conflict["typed_rent"] == 30000
    assert rep.rent_conflict["agreement_rent"] == 25000
    assert any(it.get("field") == "monthly_rent" and it.get("reason") == "rent_conflict" for it in rep.confirm_items)

    # 3% diff (25,500 vs 25,000) -> no conflict
    rep_close = analyse(TEXT, Answers(area="bengaluru", monthly_rent=25500, completion_year=2019),
                        FakeLLM(responder), current_year=2026)
    assert rep_close.rent_conflict is None


@pytest.mark.unit
def test_agreement_rent_used_for_rules_when_conflict():
    # Agreement rent is 25,000, deposit is 2,50,000 (10.0 months).
    # Typed rent is 2,00,000 -> gate sees 2,00,000, but deposit rule MUST still use 25,000 (10.0 months, not 1.25!).
    rep = analyse(TEXT, Answers(area="bengaluru", monthly_rent=200000, completion_year=2019),
                  FakeLLM(responder), current_year=2026)
    assert rep.key_facts.monthly_rent == 25000
    assert rep.key_facts.deposit_months == 10.0
    mta = next(f for c in rep.clauses for f in c.flags if any(ci.id == "MTA-11-1" for ci in f.citations))
    assert "10.0" in mta.message
