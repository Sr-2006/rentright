"""Indic-script OCR checks for WP-08 (skipped cleanly when Tesseract or Indic packs are absent)."""
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _missing_packs() -> list[str]:
    from ingest.document import missing_ocr_packs, tesseract_available

    if not tesseract_available():
        return ["tesseract-binary"]
    return missing_ocr_packs()


_MISSING = _missing_packs()


def _indic_font(size: int = 36):
    for fp in (
        "C:/Windows/Fonts/Nirmala.ttc",
        "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    ):
        if Path(fp).exists():
            return ImageFont.truetype(fp, size)
    return ImageFont.load_default(size=size)


@pytest.mark.requires_tesseract_packs
@pytest.mark.skipif(bool(_MISSING), reason=f"Tesseract or Indic packs missing on host: {', '.join(_MISSING)}")
@pytest.mark.parametrize(
    ("code", "sample"),
    [
        ("kn", "ಮಾಸಿಕ ಬಾಡಿಗೆ ರೂ ೨೫,೦೦೦"),
        ("hi", "मासिक किराया रु 25,000"),
        ("te", "నెలవారీ అద్దె రూ 25,000"),
        ("ta", "மாத வாடகை ரூ 25,000"),
        ("ml", "പ്രതിമാസ വാടക രൂ 25,000"),
    ],
)
def test_indic_ocr_smoke(tmp_path, code, sample):
    from ingest import document as doc_mod

    im = Image.new("RGB", (900, 180), (255, 255, 255))
    d = ImageDraw.Draw(im)
    d.text((30, 50), sample, fill=(0, 0, 0), font=_indic_font(36))
    img_p = tmp_path / f"{code}.png"
    im.save(img_p)
    doc = doc_mod.read_document([img_p])
    assert doc.text.strip()
