import difflib
import tempfile
import textwrap
import unittest
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from ingest import read_document
from ingest.document import tesseract_available

FIX = Path(__file__).parent / "fixtures"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"
FALLBACK_FONTS = (
    FONT,
    "C:/Windows/Fonts/arial.ttf",
    "C:/Windows/Fonts/times.ttf",
    "C:/Windows/Fonts/calibri.ttf",
)
TEXT = (FIX / "sample_agreement.txt").read_text(encoding="utf-8")
PAGE_TEXT = TEXT[TEXT.index("1. The tenancy"):TEXT.index("6. At the time")].strip()


def _load_font(size: int = 30):
    for fp in FALLBACK_FONTS:
        if Path(fp).exists():
            return ImageFont.truetype(fp, size)
    return ImageFont.load_default(size=size)


def render_page(text: str, path: Path, angle: float = 0, blur: float = 0) -> Path:
    img = Image.new("RGB", (1654, 2339), "white")  # A4 at 200 dpi
    d = ImageDraw.Draw(img)
    font = _load_font(30)
    y = 120
    for para in text.split("\n\n"):
        for line in textwrap.wrap(" ".join(para.split()), 78):
            d.text((120, y), line, fill="black", font=font)
            y += 44
        y += 30
    if angle:
        img = img.rotate(angle, expand=True, fillcolor="white")
    if blur:
        img = img.filter(ImageFilter.GaussianBlur(blur))
    img.save(path)
    return path


def similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, " ".join(a.split()), " ".join(b.split())).ratio()


@unittest.skipUnless(tesseract_available(), "Tesseract not installed")
class TestOCR(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_clean_photo_reads_accurately(self):
        doc = read_document([render_page(PAGE_TEXT, self.dir / "p1.png")])
        self.assertGreater(similarity(doc.text, PAGE_TEXT), 0.95)
        self.assertIn("2,50,000", doc.text)
        self.assertTrue(doc.pages[0].ok, doc.pages[0])

    def test_skewed_photo_still_reads(self):
        doc = read_document([render_page(PAGE_TEXT, self.dir / "skew.png", angle=3)])
        self.assertGreater(similarity(doc.text, PAGE_TEXT), 0.9)

    def test_blurry_photo_flagged(self):
        doc = read_document([render_page(PAGE_TEXT, self.dir / "blur.png", blur=4)])
        self.assertFalse(doc.pages[0].ok)
        self.assertTrue(any("retake" in w for w in doc.warnings))

    def test_word_boxes_cover_a_phrase(self):
        doc = read_document([render_page(PAGE_TEXT, self.dir / "p2.png")])
        i = doc.text.index("security deposit")
        boxes = doc.boxes_for_span(i, i + len("security deposit"))
        self.assertTrue(boxes)
        b = boxes[0]
        self.assertTrue(0 < b["x"] < 1 and 0 < b["y"] < 1 and b["w"] > 0)

    def test_scanned_pdf_uses_ocr(self):
        img = Image.open(render_page(PAGE_TEXT, self.dir / "scan.png"))
        pdf = self.dir / "scan.pdf"
        img.save(pdf, "PDF", resolution=200)
        doc = read_document([pdf])
        self.assertEqual(doc.pages[0].source, "ocr")
        self.assertGreater(similarity(doc.text, PAGE_TEXT), 0.95)


class TestTextPDF(unittest.TestCase):
    def test_pdf_text_layer_used(self):
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "typed.pdf"
            c = canvas.Canvas(str(path), pagesize=A4)
            y = 800
            for para in PAGE_TEXT.split("\n\n"):
                for line in textwrap.wrap(" ".join(para.split()), 90):
                    c.drawString(50, y, line)
                    y -= 14
                y -= 10
            c.save()
            doc = read_document([path])
            self.assertEqual(doc.pages[0].source, "pdf_text")
            self.assertGreater(similarity(doc.text, PAGE_TEXT), 0.97)
            self.assertIsNotNone(doc.pages[0].preview_b64())


if __name__ == "__main__":
    unittest.main()
