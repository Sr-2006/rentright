"""Wording and verification-status tests (WP-11 / F-15)."""
import json
from pathlib import Path

import pytest

from i18n.languages import TRANSLATED
from pipeline.llm.fake import FakeLLM
from pipeline.report import LABEL_LEGEND, LABEL_TEXT, LABEL_TEXT_PENDING
from pipeline.run import Answers, analyse
from tests.fixtures.sample_llm import responder

ROOT = Path(__file__).resolve().parent.parent
TEXT = (ROOT / "tests" / "fixtures" / "sample_agreement.txt").read_text(encoding="utf-8")


@pytest.mark.unit
def test_pending_label_used_for_review_required_entries():
    rep = analyse(TEXT, Answers(completion_year=2019), FakeLLM(responder), current_year=2026)
    ca74 = next(f for c in rep.clauses for f in c.flags if any(ci.id == "CA-74" for ci in f.citations))
    assert ca74.label == "CONFLICTS_WITH_BINDING_LAW"
    assert ca74.label_text == LABEL_TEXT_PENDING["CONFLICTS_WITH_BINDING_LAW"]
    assert ca74.label_text == "May conflict with law (lawyer check pending)"
    assert ca74.verification_pending is True
    assert "not yet had this provision checked by a lawyer" in (ca74.verification_note or "").lower()
    assert rep.summary.attention_pending >= 1


@pytest.mark.unit
def test_verified_entries_keep_standard_label():
    rep = analyse(TEXT, Answers(completion_year=2019), FakeLLM(responder), current_year=2026)
    # MTA-11-1 (deposit) has review_required: false
    mta = next(f for c in rep.clauses for f in c.flags if any(ci.id == "MTA-11-1" for ci in f.citations))
    assert mta.label == "DEPARTS_FROM_BENCHMARK"
    assert mta.label_text == LABEL_TEXT["DEPARTS_FROM_BENCHMARK"]
    assert mta.verification_pending is False


@pytest.mark.unit
def test_pending_text_has_no_forbidden_certainty_words():
    forbidden = ("illegal", "unlawful", "void", "conflicts with law", "breaks the law")
    for text in LABEL_TEXT_PENDING.values():
        low = text.lower()
        for word in forbidden:
            assert word not in low, f"Forbidden certainty word {word!r} in {text!r}"


@pytest.mark.unit
def test_label_legend_keys_in_all_languages():
    assert set(LABEL_LEGEND) == set(LABEL_TEXT)
    glossary = json.loads((ROOT / "i18n" / "glossary.json").read_text(encoding="utf-8"))
    for label_key in LABEL_TEXT:
        assert label_key in glossary["label_legend"]
        for code in TRANSLATED:
            assert glossary["label_legend"][label_key].get(code), f"Missing {label_key} legend in {code}"
    for code in ("en", *TRANSLATED):
        ui = json.loads((ROOT / "web" / "i18n" / f"{code}.json").read_text(encoding="utf-8"))
        for k in (
            "legend_title",
            "legend_CONFLICTS_WITH_BINDING_LAW",
            "legend_ONE_SIDED_VS_REFERENCE",
            "legend_DEPARTS_FROM_LEGAL_DEFAULT",
            "legend_DEPARTS_FROM_BENCHMARK",
            "pending_lawyer_note",
            "attention_pending_note",
        ):
            assert ui.get(k), f"Missing UI key {k} in {code}.json"
