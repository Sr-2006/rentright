"""Read PDFs, Word docs, text files and images into one text with word boxes and safety checks."""
import base64
import concurrent.futures
import io
import logging
import os
import re
import shutil
import warnings
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageOps

from i18n.languages import LANGUAGES, OCR_PACKS

from . import preprocess as pp

log = logging.getLogger("rentright.ingest")
MAX_PAGES = 15
MAX_LONG_EDGE = 4000
MAX_TXT_BYTES = 20 * 1024 * 1024
MAX_DOCX_CHARS = 500_000
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".tif", ".tiff", ".bmp"}
MIN_CONF, MIN_BLUR = 55.0, 60.0

Image.MAX_IMAGE_PIXELS = 60_000_000

try:
    import pillow_heif  # type: ignore
    pillow_heif.register_heif_opener()
    HEIF_AVAILABLE = True
except (ImportError, OSError):
    HEIF_AVAILABLE = False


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
    psm_used: int = 6
    ocr_langs: str = "eng"

    def preview_b64(self) -> str | None:
        return base64.b64encode(self.preview_jpeg).decode() if self.preview_jpeg else None


@dataclass
class Document:
    text: str = ""
    pages: list[Page] = field(default_factory=list)
    words: list[Word] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    low_conf_words: list[dict] = field(default_factory=list)
    digit_repairs: list[dict] = field(default_factory=list)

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


def sniff_magic(ext: str, head: bytes) -> bool:
    """Verify file magic bytes match the claimed extension."""
    ext = ext.lower()
    if ext == ".pdf":
        return head.startswith(b"%PDF")
    if ext in (".jpg", ".jpeg"):
        return head.startswith(b"\xff\xd8\xff")
    if ext == ".png":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == ".webp":
        return len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    if ext in (".tif", ".tiff"):
        return head[:4] in (b"II*\x00", b"MM\x00*")
    if ext == ".bmp":
        return head.startswith(b"BM")
    if ext in (".heic", ".heif"):
        return len(head) >= 12 and head[4:8] == b"ftyp"
    if ext == ".docx":
        return head.startswith((b"PK\x03\x04", b"PK\x05\x06"))
    if ext == ".txt":
        if not head:
            return False
        if head.startswith((b"%PDF", b"\x89PNG", b"\xff\xd8\xff", b"PK\x03\x04", b"MZ", b"\x7fELF")):
            return False
        return not (b"\x00" in head and not head.startswith((b"\xff\xfe", b"\xfe\xff")))
    return False


def find_tesseract() -> str | None:
    """Discover tesseract executable (TESSERACT_CMD env, PATH, then standard Windows locations)."""
    candidates: list[str] = []
    env_cmd = os.getenv("TESSERACT_CMD", "").strip()
    if env_cmd:
        candidates.append(env_cmd)
    which_cmd = shutil.which("tesseract")
    if which_cmd:
        candidates.append(which_cmd)
    candidates.extend([
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    ])
    for cand in candidates:
        if cand and Path(cand).is_file():
            return str(cand)
    return which_cmd


def _configure_pytesseract() -> None:
    cmd = find_tesseract()
    if cmd:
        import pytesseract
        if hasattr(pytesseract, "pytesseract"):
            pytesseract.pytesseract.tesseract_cmd = cmd


def ocr_languages() -> str:
    """The Tesseract language string, with whichever Indian packs are installed."""
    try:
        _configure_pytesseract()
        import pytesseract
        langs = set(pytesseract.get_languages(config=""))
    except (ImportError, OSError, RuntimeError):
        return "eng"
    return "+".join(["eng"] + [p for p in OCR_PACKS if p in langs])


def missing_ocr_packs() -> list[str]:
    """Packs that are not installed, so photos in those scripts will not be read."""
    installed = ocr_languages().split("+")
    return [p for p in OCR_PACKS if p not in installed]


def tesseract_available() -> bool:
    return find_tesseract() is not None


def _preview(img: Image.Image) -> bytes:
    p = img.convert("RGB")
    p.thumbnail((900, 1300))
    buf = io.BytesIO()
    p.save(buf, "JPEG", quality=70)
    return buf.getvalue()


def _open_image(path: Path) -> Image.Image:
    ext = path.suffix.lower()
    with open(path, "rb") as f:
        head = f.read(32)
    if not sniff_magic(ext, head):
        raise ValueError(f"File content does not match its {ext} extension.")
    if ext in (".heic", ".heif") and not HEIF_AVAILABLE:
        raise ValueError("HEIC photos cannot be opened here. Please share the photo as JPEG.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            img = Image.open(path)
            if getattr(img, "is_animated", False) or getattr(img, "n_frames", 1) > 1:
                raise ValueError("Animated images are not supported.")
            w, h = img.size
            if w * h > Image.MAX_IMAGE_PIXELS:
                raise ValueError("This photo is too large.")
            img = ImageOps.exif_transpose(img)
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as e:
        raise ValueError("This photo is too large.") from e
    except ValueError:
        raise
    except OSError as e:
        raise ValueError("This image file could not be opened. Try saving it as JPEG or PNG.") from e
    if max(img.size) > MAX_LONG_EDGE:
        img.thumbnail((MAX_LONG_EDGE, MAX_LONG_EDGE), Image.Resampling.LANCZOS)
    return img


def _read_txt(path: Path) -> str:
    raw = path.read_bytes()
    if len(raw) > MAX_TXT_BYTES:
        raise ValueError("Text file is too large (20 MB maximum).")
    if not raw:
        raise ValueError("Text file is empty.")
    if not sniff_magic(".txt", raw[:64]):
        raise ValueError("File content does not look like plain text.")
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")) or b"\x00" in raw[:256]:
        encodings: tuple[str, ...] = ("utf-16", "utf-8", "cp1252")
    else:
        encodings = ("utf-8", "cp1252")
    text = None
    for enc in encodings:
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError("Text file encoding could not be read.")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _read_docx(path: Path) -> str:
    if path.stat().st_size > MAX_TXT_BYTES:
        raise ValueError("Word file is too large (20 MB maximum).")
    with open(path, "rb") as f:
        head = f.read(16)
    if not sniff_magic(".docx", head):
        raise ValueError("File content does not match .docx format.")
    try:
        with zipfile.ZipFile(path, "r") as zf:
            names = set(zf.namelist())
    except zipfile.BadZipFile as e:
        raise ValueError("This Word file is corrupted.") from e
    if any(n.lower().endswith("vbaproject.bin") for n in names):
        raise ValueError("Word documents with macros are not supported.")
    if "word/document.xml" not in names:
        raise ValueError("File content does not match .docx format.")

    import docx
    from docx.oxml.ns import qn
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = docx.Document(str(path))
    parts: list[str] = []
    list_counter = 0
    for child in doc.element.body.iterchildren():
        if child.tag.endswith("}p"):
            para = Paragraph(child, doc)
            txt = para.text.strip()
            if not txt:
                continue
            ppr = child.find(qn("w:pPr"))
            has_num = ppr is not None and ppr.find(qn("w:numPr")) is not None
            if has_num and not txt[0].isdigit():
                list_counter += 1
                txt = f"{list_counter}. {txt}"
            elif not has_num:
                list_counter = 0
            parts.append(txt)
        elif child.tag.endswith("}tbl"):
            list_counter = 0
            tbl = Table(child, doc)
            row_lines = []
            for row in tbl.rows:
                cells = [" ".join(c.text.split()) for c in row.cells]
                if any(cells):
                    row_lines.append(" | ".join(cells))
            if row_lines:
                parts.append("\n".join(row_lines))
    joined = "\n\n".join(parts)
    if len(joined) > MAX_DOCX_CHARS:
        raise ValueError("This Word document is too long (more than 200 pages).")
    return joined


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


_NUM_TOKEN_RX = re.compile(r"(?<![A-Za-z])[\dOlISo][\d,./OlISo]*(?![A-Za-z])")
_DIGIT_MAP = str.maketrans({"O": "0", "o": "0", "l": "1", "I": "1", "S": "5"})
LOW_WORD_CONF = 40.0
PSM_ORDER = (6, 4, 3)


def fix_ocr_digits(text: str, page_no: int = 0) -> tuple[str, list[dict]]:
    """Repair unambiguous OCR slips (O->0, l/I->1, S->5) only inside numeric tokens."""
    repairs: list[dict] = []

    def _repl(m: re.Match[str]) -> str:
        tok = m.group(0)
        if not any(ch.isdigit() for ch in tok):
            return tok
        fixed = tok.translate(_DIGIT_MAP)
        if fixed != tok:
            repairs.append({"before": tok, "after": fixed, "page": page_no})
        return fixed

    return _NUM_TOKEN_RX.sub(_repl, text), repairs


def choose_page_ocr_langs(sample_text: str, installed: set[str] | None = None) -> tuple[str, list[str]]:
    """Pick per-page Tesseract language string and any missing script packs detected."""
    inst = installed if installed is not None else set(ocr_languages().split("+"))
    selected = ["eng"]
    missing: list[str] = []
    for lang in LANGUAGES.values():
        if lang.tesseract and lang.share_of(sample_text) >= 0.08:
            if lang.tesseract in inst:
                if lang.tesseract not in selected:
                    selected.append(lang.tesseract)
            elif lang.tesseract not in missing:
                missing.append(lang.tesseract)
    return "+".join(selected), missing


def detect_and_fix_rotation(img: Image.Image) -> tuple[Image.Image, int]:
    """Use Tesseract OSD to detect 90/180/270 page rotation; rotate upright when confident."""
    try:
        import pytesseract
        osd = pytesseract.image_to_osd(img, output_type=pytesseract.Output.DICT)
    except (ImportError, OSError, RuntimeError, ValueError, TypeError):
        return img, 0
    try:
        rot = int(osd.get("rotate", 0) or 0)
        conf = float(osd.get("orientation_conf", 0.0) or 0.0)
    except (TypeError, ValueError):
        return img, 0
    if rot in (90, 180, 270) and conf >= 2.0:
        return img.rotate(-rot, expand=True), rot
    return img, 0


def _run_psm_pass(clean, langs: str, psm: int, pytesseract):
    data = pytesseract.image_to_data(
        clean, lang=langs, config=f"--psm {psm}", output_type=pytesseract.Output.DICT
    )
    confs = [float(c) for c in data.get("conf", []) if float(c) >= 0]
    mean_conf = (sum(confs) / len(confs)) if confs else 0.0
    words_txt = [str(w).strip() for w in data.get("text", []) if str(w).strip()]
    return mean_conf, data, " ".join(words_txt)


def _ocr_page(
    img: Image.Image,
    page_no: int,
    b: _Builder,
    langs: str,
    doc: Document | None = None,
    progress_cb: Callable[[int, str], None] | None = None,
) -> Page:
    _configure_pytesseract()
    import pytesseract

    img, _ = detect_and_fix_rotation(img)
    w_img, h_img = img.size
    gray = pp.to_gray(img)
    blur = pp.blur_score(gray)
    crop, (x0, y0) = pp.crop_borders(gray)
    crop, _ = pp.deskew(crop)
    clean = pp.binarise(crop)

    best_conf, best_data, best_txt = _run_psm_pass(clean, langs, 6, pytesseract)
    best_psm = 6
    if best_conf < 60.0:
        for alt_psm in (4, 3):
            alt_conf, alt_data, alt_txt = _run_psm_pass(clean, langs, alt_psm, pytesseract)
            if alt_conf > best_conf:
                best_conf, best_data, best_txt, best_psm = alt_conf, alt_data, alt_txt, alt_psm

    # Per-page script detection & language retry when extra pack available
    used_langs = langs
    if doc is not None and best_txt:
        installed_set = set(langs.split("+")) if langs else {"eng"}
        page_langs, miss_packs = choose_page_ocr_langs(best_txt, installed=installed_set)
        for mp in miss_packs:
            lang_name = OCR_PACKS.get(mp, mp)
            msg = f"Page {page_no + 1} has {lang_name} text, but Tesseract pack '{mp}' is not installed."
            if msg not in doc.warnings:
                doc.warnings.append(msg)
        if page_langs != langs:
            used_langs = page_langs
            rerun_conf, rerun_data, _ = _run_psm_pass(clean, used_langs, best_psm, pytesseract)
            if page_langs == "eng" or rerun_conf >= best_conf - 2.0:
                best_conf, best_data = rerun_conf, rerun_data

    last_line = None
    for i, raw_txt in enumerate(best_data.get("text", [])):
        txt = str(raw_txt).strip()
        if not txt:
            continue
        fixed_txt, reps = fix_ocr_digits(txt, page_no=page_no)
        if doc is not None and reps:
            doc.digit_repairs.extend(reps)
        line = (best_data["block_num"][i], best_data["par_num"][i], best_data["line_num"][i])
        if last_line is not None:
            b.add("\n" if line != last_line else " ")
            if line[:2] != last_line[:2]:
                b.add("\n")
        last_line = line
        box = (
            (best_data["left"][i] + x0) / max(w_img, 1),
            (best_data["top"][i] + y0) / max(h_img, 1),
            best_data["width"][i] / max(w_img, 1),
            best_data["height"][i] / max(h_img, 1),
        )
        b.word(fixed_txt, page_no, box)
        c = float(best_data["conf"][i])
        if 0 <= c < LOW_WORD_CONF and doc is not None:
            doc.low_conf_words.append({"word": fixed_txt, "page": page_no, "conf": round(c, 1)})

    page = Page(
        page_no,
        w_img,
        h_img,
        "ocr",
        round(best_conf, 1),
        round(blur, 1),
        preview_jpeg=_preview(img),
        psm_used=best_psm,
        ocr_langs=used_langs,
    )
    if blur < MIN_BLUR or best_conf < MIN_CONF:
        page.ok = False
        page.problem = "blurry" if blur < MIN_BLUR else "hard to read"
    if progress_cb is not None:
        progress_cb(page_no, "ocr")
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


def _read_pdf_file(path: Path, start_page_no: int, b: _Builder, langs: str, doc: Document) -> tuple[int, bool]:
    import pdfplumber
    import pypdfium2 as pdfium
    from pdfminer.pdfdocument import PDFPasswordIncorrect

    with open(path, "rb") as f:
        head = f.read(16)
    if not sniff_magic(".pdf", head):
        raise ValueError("File content does not match .pdf format.")

    pdf_doc = None
    try:
        pdf_doc = pdfium.PdfDocument(str(path))
    except pdfium.PdfiumError as e:
        msg = str(e).lower()
        if "password" in msg:
            raise ValueError("This PDF is password protected.") from e
        raise ValueError("This PDF is corrupted or could not be read.") from e

    page_no = start_page_no
    hit_limit = False
    try:
        if len(pdf_doc) == 0:
            raise ValueError("This PDF has no pages.")
        try:
            with pdfplumber.open(path) as pdf:
                if len(pdf.pages) == 0:
                    raise ValueError("This PDF has no pages.")
                for i, pl_page in enumerate(pdf.pages):
                    if page_no >= MAX_PAGES:
                        hit_limit = True
                        break
                    if b.pos:
                        b.add("\n\n")
                    w_pt = max(float(pl_page.width or 1), 1.0)
                    h_pt = max(float(pl_page.height or 1), 1.0)
                    scale = min(300.0 / 72.0, float(MAX_LONG_EDGE) / max(w_pt, h_pt))
                    img = pdf_doc[i].render(scale=scale).to_pil()
                    if _pdf_text_page(pl_page, page_no, b):
                        doc.pages.append(Page(page_no, img.width, img.height, "pdf_text",
                                              preview_jpeg=_preview(img)))
                    else:
                        if not tesseract_available():
                            raise RuntimeError("This PDF is scanned and Tesseract OCR is not installed.")
                        doc.pages.append(_ocr_page(img, page_no, b, langs, doc=doc))
                    page_no += 1
        except PDFPasswordIncorrect as e:
            raise ValueError("This PDF is password protected.") from e
        except ValueError:
            raise
        except RuntimeError:
            raise
        except Exception as e:
            raise ValueError("This PDF is corrupted or could not be read.") from e
    finally:
        if pdf_doc is not None:
            pdf_doc.close()
    return page_no, hit_limit


def read_document(
    paths: list[Path],
    progress_cb: Callable[[int, str], None] | None = None,
) -> Document:
    """Read files in order. PDFs use their text layer when present, otherwise OCR."""
    doc, b = Document(), _Builder()
    langs = ocr_languages()
    missing = missing_ocr_packs()
    if missing:
        names = ", ".join(OCR_PACKS[p] for p in missing)
        doc.warnings.append(f"OCR for {names} is not installed, so text in those scripts will not be read "
                            f"from photos. Install the Tesseract language packs: {' '.join(missing)}.")
    page_no = 0
    hit_page_limit = False

    def next_page_sep():
        if b.pos:
            b.add("\n\n")

    per_page_timeout = float(os.getenv("PDF_PAGE_TIMEOUT_S", "10"))
    ocr_timeout = float(os.getenv("OCR_PAGE_TIMEOUT_S", "40"))

    def _run_ocr_with_timeout(img: Image.Image, cur_page: int) -> Page | None:
        page_b = _Builder()
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        fut = pool.submit(_ocr_page, img, cur_page, page_b, langs, doc, progress_cb)
        try:
            page_obj = fut.result(timeout=ocr_timeout)
        except concurrent.futures.TimeoutError:
            doc.warnings.append(f"Page {cur_page + 1} timed out during OCR after {ocr_timeout:g}s; partial text kept.")
            return None
        finally:
            pool.shutdown(wait=False)
        next_page_sep()
        offset = b.pos
        b.add("".join(page_b.parts))
        for w in page_b.words:
            b.words.append(Word(w.text, w.page, w.box, w.start + offset, w.end + offset))
        return page_obj

    for path in paths:
        path = Path(path)
        ext = path.suffix.lower()
        if ext == ".docm":
            raise ValueError("Macro-enabled Word documents (.docm) are not supported.")
        if ext == ".pdf":
            if page_no >= MAX_PAGES:
                hit_page_limit = True
                break
            pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
            fut = pool.submit(_read_pdf_file, path, page_no, b, langs, doc)
            try:
                page_no, pdf_hit = fut.result(timeout=per_page_timeout * MAX_PAGES)
                if pdf_hit:
                    hit_page_limit = True
            except concurrent.futures.TimeoutError as e:
                raise ValueError("Reading this PDF took too long and timed out.") from e
            finally:
                pool.shutdown(wait=False)
        elif ext in IMAGE_EXT:
            if page_no >= MAX_PAGES:
                hit_page_limit = True
                break
            img = _open_image(path)
            if not tesseract_available():
                raise RuntimeError("Tesseract OCR is not installed, so photos cannot be read.")
            page_res = _run_ocr_with_timeout(img, page_no)
            if page_res is not None:
                doc.pages.append(page_res)
            page_no += 1
        elif ext == ".txt":
            next_page_sep()
            b.add(_read_txt(path))
        elif ext == ".docx":
            next_page_sep()
            b.add(_read_docx(path))
        else:
            raise ValueError(f"Unsupported file type: {path.name}")
    if hit_page_limit or page_no > MAX_PAGES:
        doc.warnings.append(f"Only the first {MAX_PAGES} pages were read.")
    for p in doc.pages:
        if not p.ok:
            doc.warnings.append(f"Page {p.index + 1} is {p.problem}; please retake it.")
    doc.text = "".join(b.parts)
    doc.words = b.words
    return doc
