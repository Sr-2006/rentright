"""Safe ingestion tests (L3): DOCX, TXT, HEIC, magic bytes, pixel bombs, PDF limits, tempdir cleanup."""
import io
import zipfile
from pathlib import Path

import docx
import pytest
from PIL import Image
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from starlette.testclient import TestClient

from api import jobs
from api.main import create_app
from i18n.translate import FakeTranslator
from ingest import read_document
from pipeline.llm.fake import FakeLLM
from tests.fixtures.sample_llm import responder

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.unit
def test_docx_paragraphs_and_tables_in_order(tmp_path):
    p = tmp_path / "agreement.docx"
    d = docx.Document()
    d.add_paragraph("1. First paragraph clause.")
    tbl = d.add_table(rows=2, cols=2)
    tbl.cell(0, 0).text = "Monthly Rent"
    tbl.cell(0, 1).text = "Rs. 25,000"
    tbl.cell(1, 0).text = "Deposit"
    tbl.cell(1, 1).text = "Rs. 2,50,000"
    d.add_paragraph("2. Final paragraph clause.")
    d.save(p)

    doc = read_document([p])
    text = doc.text
    i1 = text.index("First paragraph clause.")
    i_tbl = text.index("Monthly Rent")
    i2 = text.index("Final paragraph clause.")
    assert i1 < i_tbl < i2


@pytest.mark.unit
def test_txt_encodings(tmp_path):
    utf8_p = tmp_path / "u8.txt"
    utf8_p.write_bytes("Line one\r\nLine two — Bengaluru".encode())
    assert "Line one\nLine two — Bengaluru" in read_document([utf8_p]).text

    utf16_p = tmp_path / "u16.txt"
    utf16_p.write_bytes("Line UTF16\r\nRent Rs 25000".encode("utf-16"))
    assert "Line UTF16\nRent Rs 25000" in read_document([utf16_p]).text

    cp_p = tmp_path / "cp.txt"
    cp_p.write_bytes("Clause 1\u2013 Dash".encode("cp1252"))
    assert "Clause 1\u2013 Dash" in read_document([cp_p]).text


@pytest.mark.unit
def test_heic_roundtrip(tmp_path):
    from ingest.document import HEIF_AVAILABLE, _open_image
    p = tmp_path / "photo.heic"
    if HEIF_AVAILABLE:
        import pillow_heif
        pillow_heif.register_heif_opener()
        img = Image.new("RGB", (400, 300), "white")
        img.save(p, format="HEIF")
        opened = _open_image(p)
        assert opened.size == (400, 300)
    else:
        # Windows App Control blocked _pillow_heif native DLL; verify friendly 400 / ValueError
        p.write_bytes(b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00heicmif1")
        with pytest.raises(ValueError, match="JPEG"):
            _open_image(p)


@pytest.mark.api
def test_magic_byte_mismatch_rejected(tmp_path):
    app = create_app(FakeLLM(responder), FakeTranslator())
    client = TestClient(app)

    # PNG bytes disguised as .pdf
    buf = io.BytesIO()
    Image.new("RGB", (50, 50), "white").save(buf, format="PNG")
    res = client.post(
        "/api/analyze",
        data={"area": "bengaluru"},
        files=[("files", ("fake.pdf", buf.getvalue(), "application/pdf"))],
    )
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "file_type_mismatch"

    # Random bytes disguised as .docx
    res2 = client.post(
        "/api/analyze",
        data={"area": "bengaluru"},
        files=[("files", ("bad.docx", b"not a zip at all", "application/octet-stream"))],
    )
    assert res2.status_code == 400
    assert res2.json()["error"]["code"] == "file_type_mismatch"


@pytest.mark.unit
def test_pixel_bomb_rejected_cleanly(tmp_path):
    p = tmp_path / "bomb.png"
    old_max = Image.MAX_IMAGE_PIXELS
    try:
        Image.MAX_IMAGE_PIXELS = None
        Image.new("1", (10000, 10000), 1).save(p, format="PNG")
    finally:
        Image.MAX_IMAGE_PIXELS = old_max

    from ingest.document import _open_image
    with pytest.raises(ValueError, match="too large"):
        _open_image(p)


@pytest.mark.unit
def test_encrypted_pdf_message(tmp_path):
    import pypdfium2 as pdfium
    # Build a 1-page PDF and encrypt or test via PdfDocument; reportlab supports encrypt!
    p = tmp_path / "locked.pdf"
    c = canvas.Canvas(str(p), pagesize=A4, encrypt="secret")
    c.drawString(50, 750, "Secret rental agreement text.")
    c.save()
    assert pdfium is not None
    with pytest.raises(ValueError, match="password protected"):
        read_document([p])


@pytest.mark.unit
def test_corrupt_pdf_message(tmp_path):
    p = tmp_path / "corrupt.pdf"
    p.write_bytes(b"%PDF-1.4\n%corrupt_garbage_data")
    with pytest.raises(ValueError, match="corrupt|read|PDF"):
        read_document([p])


@pytest.mark.unit
def test_zero_page_pdf_message(tmp_path):
    # Minimal valid PDF header with 0 pages in catalog
    p = tmp_path / "empty.pdf"
    p.write_bytes(
        b"%PDF-1.4\n1 0 obj<< /Type /Catalog /Pages 2 0 R >>endobj\n"
        b"2 0 obj<< /Type /Pages /Kids [] /Count 0 >>endobj\n"
        b"xref\n0 3\n0000000000 65535 f \n0000000009 00000 n \n0000000058 00000 n \n"
        b"trailer<< /Size 3 /Root 1 0 R >>\nstartxref\n115\n%%EOF\n"
    )
    with pytest.raises(ValueError, match="no pages|empty|corrupt|PDF"):
        read_document([p])


@pytest.mark.unit
def test_sixteen_pages_warns_and_reads_fifteen(tmp_path):
    p = tmp_path / "sixteen.pdf"
    c = canvas.Canvas(str(p), pagesize=A4)
    for page_num in range(1, 17):
        y = 780
        for line in range(25):
            c.drawString(50, y, f"Page {page_num} clause line {line} rental terms apply.")
            y -= 20
        c.showPage()
    c.save()

    doc = read_document([p])
    assert len(doc.pages) == 15
    assert any("15 pages" in w for w in doc.warnings)


@pytest.mark.api
@pytest.mark.parametrize(
    ("filename", "payload"),
    [
        ("bad.pdf", b"not a pdf"),
        ("bad.png", b"not a png"),
        ("bad.docx", b"not a docx"),
        ("empty.txt", b""),
        ("macro.docm", b"PK\x03\x04macro"),
    ],
)
def test_tempdir_empty_after_every_failure(tmp_path, monkeypatch, filename, payload):
    tmp_root = tmp_path / "rr-tmp"
    monkeypatch.setattr(jobs, "TMP_ROOT", tmp_root)
    app = create_app(FakeLLM(responder), FakeTranslator())
    client = TestClient(app)

    res = client.post(
        "/api/analyze",
        data={"area": "bengaluru"},
        files=[("files", (filename, payload, "application/octet-stream"))],
    )
    assert res.status_code >= 400
    assert (not tmp_root.exists()) or list(tmp_root.glob("*")) == []


@pytest.mark.unit
def test_docx_with_macros_rejected(tmp_path):
    p = tmp_path / "macros.docx"
    with zipfile.ZipFile(p, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types></Types>")
        zf.writestr("word/document.xml", "<w:document/>")
        zf.writestr("word/vbaProject.bin", b"macrobytes")
    with pytest.raises(ValueError, match="macro"):
        read_document([p])
