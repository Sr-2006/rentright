"""Read PDFs and images into one text with word boxes, plus a per-page quality check."""
import base64
import io
import logging
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageOps

from i18n.languages import OCR_PACKS

from . import preprocess as pp

log = logging.getLogger("rentright.ingest")
MAX_PAGES = 15
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".tif", ".tiff", ".bmp"}
MIN_CONF, MIN_BLUR = 55.0, 60.0


@dataclass
class Word:
    text: str
    page: int
    box: tuple[float, float, float, float]  # x, y, w, h as fractions of the page
    start: int                              # offsets in Document.text
    end: int


@dataclass
class Page:
    index: int
    width: int
    height: int
    source: str                 # "pdf_text" | "ocr"
    confidence: float | None = None
    blur: float | None = None
    ok: bool = True
    problem: str | None = None
    preview_jpeg: bytes | None = None   # small image for highlighting in the app

    def preview_b64(self) -> str | None:
        return base64.b64encode(self.preview_jpeg).decode() if self.preview_jpeg else None


@dataclass
class Document:
    text: str = ""
    pages: list[Page] = field(default_factory=list)
    words: list[Word] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def boxes_for_span(self, start: int, end: int) -> list[dict]:
        """Boxes (merged per line) covering text[start:end], for highlighting a clause."""
        out: list[dict] = []
        for w in self.words:
            if w.end <= start or w.start >= end:
                continue
            x, y, bw, bh = w.box
            last = out[-1] if out else None
            if last and last["page"] == w.page and abs(last["y"] - y) < bh * 0.6:
                x1 = max(last["x"] + last["w"], x + bw)
                last["x"] = min(last["x"], x)
                last["w"] = x1 - last["x"]
                last["h"] = max(last["h"], bh)
            else:
                out.append({"page": w.page, "x": x, "y": y, "w": bw, "h": bh})
        return out


def ocr_languages() -> str:
    """The Tesseract language string, with whichever Indian packs are installed."""
    try:
        import pytesseract
        langs = set(pytesseract.get_languages(config=""))
    except Exception:
        return "eng"
    return "+".join(["eng"] + [p for p in OCR_PACKS if p in langs])


def missing_ocr_packs() -> list[str]:
    """Packs that are not installed, so photos in those scripts will not be read."""
    installed = ocr_languages().split("+")
    return [p for p in OCR_PACKS if p not in installed]


def tesseract_available() -> bool:
    return shutil.which("tesseract") is not None


def _preview(img: Image.Image) -> bytes:
    p = img.convert("RGB")
    p.thumbnail((900, 1300))
    buf = io.BytesIO()
    p.save(buf, "JPEG", quality=70)
    return buf.getvalue()


def _open_image(path: Path) -> Image.Image:
    if path.suffix.lower() in (".heic", ".heif"):
        try:
            import pillow_heif  # type: ignore
            pillow_heif.register_heif_opener()
        except ImportError as e:
            raise ValueError("HEIC photos need: pip install pillow-heif") from e
    img = Image.open(path)
    return ImageOps.exif_transpose(img)


class _Builder:
    def __init__(self):
        self.parts: list[str] = []
        self.pos = 0
        self.words: list[Word] = []

    def add(self, s: str):
        self.parts.append(s)
        self.pos += len(s)

    def word(self, text: str, page: int, box):
        start = self.pos
        self.add(text)
        self.words.append(Word(text, page, box, start, self.pos))


def _ocr_page(img: Image.Image, page_no: int, b: _Builder, langs: str) -> Page:
    import pytesseract
    W, H = img.size
    gray = pp.to_gray(img)
    blur = pp.blur_score(gray)
    crop, (x0, y0) = pp.crop_borders(gray)
    crop, _ = pp.deskew(crop)
    clean = pp.binarise(crop)
    data = pytesseract.image_to_data(clean, lang=langs, config="--psm 6",
                                     output_type=pytesseract.Output.DICT)
    confs, last_line = [], None
    for i, txt in enumerate(data["text"]):
        txt = txt.strip()
        if not txt:
            continue
        line = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        if last_line is not None:
            b.add("\n" if line != last_line else " ")
            if line[:2] != last_line[:2]:
                b.add("\n")
        last_line = line
        box = ((data["left"][i] + x0) / W, (data["top"][i] + y0) / H, data["width"][i] / W, data["height"][i] / H)
        b.word(txt, page_no, box)
        c = float(data["conf"][i])
        if c >= 0:
            confs.append(c)
    conf = sum(confs) / len(confs) if confs else 0.0
    page = Page(page_no, W, H, "ocr", round(conf, 1), round(blur, 1), preview_jpeg=_preview(img))
    if blur < MIN_BLUR or conf < MIN_CONF:
        page.ok = False
        page.problem = "blurry" if blur < MIN_BLUR else "hard to read"
    return page


def _pdf_text_page(pl_page, page_no: int, b: _Builder) -> bool:
    words = pl_page.extract_words(keep_blank_chars=False, use_text_flow=True)
    if len(words) < 20:
        return False
    W, H = float(pl_page.width), float(pl_page.height)
    last_top = None
    for w in words:
        if last_top is not None:
            gap = w["top"] - last_top
            b.add("\n\n" if gap > 1.8 * (w["bottom"] - w["top"]) else ("\n" if gap > 2 else " "))
        last_top = w["top"]
        b.word(w["text"], page_no, (w["x0"] / W, w["top"] / H, (w["x1"] - w["x0"]) / W, (w["bottom"] - w["top"]) / H))
    return True


def read_document(paths: list[Path]) -> Document:
    """Read files in order. PDFs use their text layer when present, otherwise OCR."""
    doc, b = Document(), _Builder()
    langs = ocr_languages()
    missing = missing_ocr_packs()
    if missing:
        names = ", ".join(OCR_PACKS[p] for p in missing)
        doc.warnings.append(f"OCR for {names} is not installed, so text in those scripts will not be read "
                            f"from photos. Install the Tesseract language packs: {' '.join(missing)}.")
    page_no = 0

    def next_page_sep():
        if b.pos:
            b.add("\n\n")

    for path in paths:
        path = Path(path)
        ext = path.suffix.lower()
        if ext == ".pdf":
            import pdfplumber
            import pypdfium2 as pdfium
            with pdfplumber.open(path) as pdf:
                pdf_doc = pdfium.PdfDocument(str(path))
                for i, pl_page in enumerate(pdf.pages):
                    if page_no >= MAX_PAGES:
                        break
                    next_page_sep()
                    img = pdf_doc[i].render(scale=300 / 72).to_pil()
                    if _pdf_text_page(pl_page, page_no, b):
                        doc.pages.append(Page(page_no, img.width, img.height, "pdf_text",
                                              preview_jpeg=_preview(img)))
                    else:
                        if not tesseract_available():
                            raise RuntimeError("This PDF is scanned and Tesseract OCR is not installed.")
                        doc.pages.append(_ocr_page(img, page_no, b, langs))
                    page_no += 1
                pdf_doc.close()
        elif ext in IMAGE_EXT:
            if page_no >= MAX_PAGES:
                break
            if not tesseract_available():
                raise RuntimeError("Tesseract OCR is not installed, so photos cannot be read.")
            next_page_sep()
            doc.pages.append(_ocr_page(_open_image(path), page_no, b, langs))
            page_no += 1
        elif ext == ".txt":
            next_page_sep()
            b.add(path.read_text(encoding="utf-8"))
        else:
            raise ValueError(f"Unsupported file type: {path.name}")
    if page_no >= MAX_PAGES:
        doc.warnings.append(f"Only the first {MAX_PAGES} pages were read.")
    for p in doc.pages:
        if not p.ok:
            doc.warnings.append(f"Page {p.index + 1} is {p.problem}; please retake it.")
    doc.text = "".join(b.parts)
    doc.words = b.words
    return doc
