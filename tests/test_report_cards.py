"""Report card tests (WP-12): Which law protects me? card grounded in gate and lawset only."""
import json
from pathlib import Path

import pytest

from pipeline.lawset import default_lawset
from pipeline.llm.fake import FakeLLM
from pipeline.run import Answers, analyse
from tests.fixtures.sample_llm import responder

ROOT = Path(__file__).resolve().parent.parent
TEXT = (ROOT / "tests" / "fixtures" / "sample_agreement.txt").read_text(encoding="utf-8")


@pytest.mark.unit
def test_which_law_card_text_comes_from_gate_and_lawset_only():
    ls = default_lawset()
    central_acts = {
        e["act"] for e in ls.entries.values()
        if e["authority_type"] in ("binding_central_mandatory", "binding_central_default_rule")
    }
    rep = analyse(TEXT, Answers(area="bengaluru", completion_year=2019), FakeLLM(responder), current_year=2026)
    card = rep.which_law
    assert card is not None
    assert card.applies_line == rep.gate.text
    assert "rent ceiling" in card.why_line.lower()
    assert "15 years" in card.why_line.lower()
    card_acts = {item["act"] for item in card.still_applies}
    assert card_acts <= central_acts
    assert "Transfer of Property Act, 1882" in card_acts
    assert "Registration Act, 1908" in card_acts
    assert "Indian Contract Act, 1872" in card_acts
    assert "agreement" in (card.rent_source_note or "").lower()


@pytest.mark.unit
def test_start_screen_rent_question_honest():
    en = json.loads((ROOT / "web" / "i18n" / "en.json").read_text(encoding="utf-8"))
    assert "from your agreement" in en["q_rent"].lower()
    assert "which law applies" in en["q_rent_hint"].lower()
