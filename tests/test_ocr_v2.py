"""Tests for WP-08 OCR robustness (rotation, PSM fallback, digit sanity, low-conf confirm, per-page script, timeout, /text API)."""
import sys
import time
from pathlib import Path

import pytest
from PIL import Image, ImageDraw
from starlette.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _make_sample_img(w: int = 400, h: int = 200) -> Image.Image:
    im = Image.new("RGB", (w, h), (255, 255, 255))
    d = ImageDraw.Draw(im)
    d.text((20, 40), "1. Monthly rent is Rs. 25,000/- per month.", fill=(10, 10, 10))
    return im


@pytest.mark.unit
def test_rotated_pages_recovered(monkeypatch):
    import pytesseract

    from ingest import document as doc_mod

    for rot in (90, 180, 270):
        img = _make_sample_img(400, 200).rotate(rot, expand=True)
        monkeypatch.setattr(
            pytesseract,
            "image_to_osd",
            lambda _im, _rot=rot, **_kw: {"rotate": _rot, "orientation_conf": 12.0},
            raising=False,
        )
        fixed_img, applied_rot = doc_mod.detect_and_fix_rotation(img)
        assert applied_rot == rot
        assert fixed_img.size == (400, 200)


@pytest.mark.unit
def test_noise_skew_shadow_variants_cer_below_threshold():
    from eval.ocr_cer import cer
    from ingest import document as doc_mod
    from ingest import preprocess as pp

    variants = sorted((ROOT / "eval" / "data").glob("gold-03[6-9].png")) + sorted(
        (ROOT / "eval" / "data").glob("gold-04[01].png")
    )
    assert len(variants) == 6
    for img_p in variants:
        truth_p = ROOT / "eval" / "ocr_truth" / f"{img_p.stem}.txt"
        assert truth_p.exists()
        im = Image.open(img_p)
        clean = pp.binarise(pp.deskew(pp.crop_borders(pp.to_gray(im))[0])[0])
        assert clean.shape[0] > 100 and clean.shape[1] > 100
        if doc_mod.tesseract_available():
            out = doc_mod.read_document([img_p]).text
            assert cer(truth_p.read_text(encoding="utf-8"), out) <= 0.15


@pytest.mark.unit
def test_psm_fallback_used_on_low_confidence(monkeypatch):
    from typing import ClassVar

    from ingest import document as doc_mod

    class FakePytesseract:
        class Output:
            DICT = "dict"

        psms_tried: ClassVar[list[str]] = []

        @staticmethod
        def image_to_osd(_im, **_kw):
            return {"rotate": 0, "orientation_conf": 0.0}

        @staticmethod
        def image_to_data(_im, lang="eng", config="", output_type=None):
            FakePytesseract.psms_tried.append(config)
            if "--psm 6" in config:
                conf = 35
            elif "--psm 4" in config:
                conf = 48
            else:
                conf = 88
            return {
                "text": ["Monthly", "rent", "25000"],
                "conf": [conf, conf, conf],
                "left": [10, 80, 140],
                "top": [10, 10, 10],
                "width": [60, 50, 55],
                "height": [20, 20, 20],
                "block_num": [1, 1, 1],
                "par_num": [1, 1, 1],
                "line_num": [1, 1, 1],
            }

    monkeypatch.setitem(sys.modules, "pytesseract", FakePytesseract)
    b = doc_mod._Builder()
    page = doc_mod._ocr_page(_make_sample_img(), 0, b, "eng")
    assert "--psm 6" in FakePytesseract.psms_tried
    assert "--psm 4" in FakePytesseract.psms_tried
    assert "--psm 3" in FakePytesseract.psms_tried
    assert page.psm_used == 3
    assert page.confidence == 88.0


@pytest.mark.unit
def test_digit_sanity_only_inside_numbers():
    from ingest.document import fix_ocr_digits

    raw = "Monthly rent Rs. 2S,OOO/- for 1l months. Only the Lessor stays."
    fixed, repairs = fix_ocr_digits(raw)
    assert "25,000" in fixed
    assert "11 months" in fixed
    assert "Monthly" in fixed and "Only" in fixed and "Lessor" in fixed
    assert len(repairs) >= 2


@pytest.mark.unit
def test_low_conf_number_requires_confirmation():
    from pipeline.llm import get_client
    from pipeline.run import Answers, analyse

    text = (
        "1. Monthly rent shall be Rs. 25,000/- payable on the 5th.\n"
        "2. Security deposit paid is Rs. 1,50,000/-.\n"
        "3. The tenancy shall be for 11 months."
    )
    rep = analyse(
        text,
        Answers(area="bengaluru", completion_year=2019),
        get_client("fake"),
        low_conf_words=[{"word": "25,000/-", "page": 0, "conf": 28.0}],
    )
    reasons = [c.get("reason") for c in rep.confirm_items]
    assert "low_conf_ocr" in reasons


@pytest.mark.unit
def test_per_page_language_string():
    from ingest.document import choose_page_ocr_langs

    langs_kn, missing_kn = choose_page_ocr_langs("ಮಾಸಿಕ ಬಾಡಿಗೆ ರೂ. ೨೫,೦೦೦", installed={"eng", "kan"})
    assert langs_kn == "eng+kan"
    assert missing_kn == []

    langs_miss, missing_miss = choose_page_ocr_langs("ಮಾಸಿಕ ಬಾಡಿಗೆ ರೂ. ೨೫,೦೦೦", installed={"eng"})
    assert langs_miss == "eng"
    assert "kan" in missing_miss


@pytest.mark.unit
def test_page_timeout_keeps_partial_text(monkeypatch, tmp_path):
    from ingest import document as doc_mod

    p1 = tmp_path / "p1.png"
    p2 = tmp_path / "p2.png"
    _make_sample_img().save(p1)
    _make_sample_img().save(p2)

    monkeypatch.setenv("OCR_PAGE_TIMEOUT_S", "0.15")
    monkeypatch.setattr(doc_mod, "tesseract_available", lambda: True)
    monkeypatch.setattr(doc_mod, "ocr_languages", lambda: "eng")
    monkeypatch.setattr(doc_mod, "missing_ocr_packs", list)

    def fake_ocr(img, page_no, b, langs, doc=None, progress_cb=None):
        if page_no == 0:
            b.word("Monthly", 0, (0.1, 0.1, 0.2, 0.1))
            b.add(" ")
            b.word("rent", 0, (0.3, 0.1, 0.2, 0.1))
            return doc_mod.Page(0, 400, 200, "ocr", 90.0, 120.0)
        time.sleep(0.4)
        return doc_mod.Page(1, 400, 200, "ocr", 90.0, 120.0)

    monkeypatch.setattr(doc_mod, "_ocr_page", fake_ocr)
    doc = doc_mod.read_document([p1, p2])
    assert "Monthly rent" in doc.text
    assert any("timed out" in w.lower() for w in doc.warnings)


@pytest.mark.unit
def test_job_text_endpoint_returns_masked_only():
    from api.main import create_app
    from pipeline.llm import get_client

    app = create_app(llm=get_client("fake"))
    client = TestClient(app)
    secret_phone = "9876543210"
    secret_email = "private.tenant@example.invalid"
    text = (
        f"RENTAL AGREEMENT between Landlord and Tenant ({secret_phone}, {secret_email}).\n\n"
        "1. The tenancy is for 11 months from 01 June 2026.\n"
        "2. Monthly rent is Rs. 25,000/- and security deposit is Rs. 2,50,000/-."
    )
    r = client.post("/api/analyze", data={"text": text, "area": "bengaluru"})
    assert r.status_code == 202
    jid = r.json()["job_id"]
    for _ in range(50):
        st = client.get(f"/api/jobs/{jid}").json()
        if st["status"] in ("done", "failed"):
            break
        time.sleep(0.05)

    res = client.get(f"/api/jobs/{jid}/text")
    assert res.status_code == 200
    body = res.json()
    assert body["masked"] is True
    assert body["pages"]
    joined = "\n".join(p["text"] for p in body["pages"])
    assert secret_phone not in joined
    assert secret_email not in joined
    assert "25,000" in joined
