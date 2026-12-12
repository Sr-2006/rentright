"""Tests for WP-29 reproducible gold evaluation set (`tools/make_gold.py`)."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
GOLD_DIR = ROOT / "eval" / "data"
OCR_TRUTH_DIR = ROOT / "eval" / "ocr_truth"
MANIFEST = ROOT / "eval" / "manifest.json"


def _verhoeff_valid(digits: str) -> bool:
    """Return True iff 12-digit string passes Aadhaar's Verhoeff checksum."""
    d_table = [
        [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
        [1, 2, 3, 4, 0, 6, 7, 8, 9, 5],
        [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
        [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
        [4, 0, 1, 2, 3, 9, 5, 6, 7, 8],
        [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
        [6, 5, 9, 8, 7, 1, 0, 4, 3, 2],
        [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
        [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
        [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
    ]
    p_table = [
        [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
        [1, 5, 7, 6, 2, 8, 3, 0, 9, 4],
        [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
        [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
        [9, 4, 5, 3, 1, 2, 6, 8, 7, 0],
        [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
        [2, 7, 9, 3, 8, 0, 6, 4, 1, 5],
        [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
    ]
    c = 0
    for i, ch in enumerate(reversed(digits)):
        c = d_table[c][p_table[i % 8][int(ch)]]
    return c == 0


@pytest.mark.unit
def test_generator_is_deterministic():
    script = ROOT / "tools" / "make_gold.py"
    assert script.exists()
    subprocess.run([sys.executable, str(script)], check=True, cwd=str(ROOT))
    first = MANIFEST.read_text(encoding="utf-8")
    subprocess.run([sys.executable, str(script)], check=True, cwd=str(ROOT))
    second = MANIFEST.read_text(encoding="utf-8")
    assert first == second
    manifest = json.loads(second)
    assert manifest["count"] >= 40
    assert len(manifest["files"]) >= 40


@pytest.mark.unit
def test_every_label_file_validates_against_schema():
    gold_labels = sorted(GOLD_DIR.glob("gold-*.json"))
    assert len(gold_labels) >= 40
    test_count = 0
    for p in gold_labels:
        data = json.loads(p.read_text(encoding="utf-8"))
        assert data.get("synthetic") is True, p.name
        assert data.get("split") in ("dev", "test"), p.name
        if data["split"] == "test":
            test_count += 1
        assert data.get("kind"), p.name
        assert "expected_gate" in data, p.name
        assert "expected_flags" in data, p.name
        assert "expected_gaps" in data, p.name
        assert "expected_facts" in data, p.name
        assert "expected_money" in data, p.name
        assert "expected_dates" in data, p.name
        assert isinstance(data.get("pii"), list), p.name
    ratio = test_count / len(gold_labels)
    assert 0.55 <= ratio <= 0.65, f"Expected ~60% test split, got {ratio:.2f}"


@pytest.mark.unit
def test_clean_controls_have_no_expected_flags_or_gaps():
    controls = []
    for p in sorted(GOLD_DIR.glob("gold-*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        if d.get("kind") == "clean_control":
            controls.append((p.name, d))
            assert d["expected_flags"] == [], p.name
            assert d["expected_gaps"] == [], p.name
    assert len(controls) == 5


@pytest.mark.unit
def test_pii_strings_present_in_text():
    for p in sorted(GOLD_DIR.glob("gold-*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        txt_p = GOLD_DIR / f"{p.stem}.txt"
        if txt_p.exists() and d.get("pii"):
            raw = txt_p.read_text(encoding="utf-8")
            for item in d["pii"]:
                assert item in raw, f"{item!r} missing in {txt_p.name}"


@pytest.mark.unit
def test_no_real_looking_aadhaar():
    import re
    seen = 0
    for txt_p in sorted(GOLD_DIR.glob("gold-*.txt")):
        raw = txt_p.read_text(encoding="utf-8")
        for m in re.finditer(r"(?<!\d)([2-9]\d{3})[ -]?(\d{4})[ -]?(\d{4})(?!\d)", raw):
            seen += 1
            digits = m.group(1) + m.group(2) + m.group(3)
            assert not _verhoeff_valid(digits), f"Accidental valid Aadhaar checksum in {txt_p.name}: {digits}"
    assert seen >= 5


@pytest.mark.unit
def test_ocr_variants_have_ground_truth():
    ocr_labels = []
    for p in sorted(GOLD_DIR.glob("gold-*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        if d.get("kind") == "ocr_variant":
            ocr_labels.append((p, d))
            img_p = GOLD_DIR / f"{p.stem}.png"
            truth_p = OCR_TRUTH_DIR / f"{p.stem}.txt"
            assert img_p.exists(), f"Missing OCR PNG {img_p}"
            assert truth_p.exists(), f"Missing OCR ground truth {truth_p}"
            assert len(truth_p.read_text(encoding="utf-8").strip()) > 100
    assert len(ocr_labels) == 6
    assert (ROOT / "docs" / "EVAL_PROTOCOL.md").exists()
