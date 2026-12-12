import json
import os
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import uuid
from pathlib import Path

_TMP = tempfile.TemporaryDirectory()
os.environ["RENTRIGHT_TMP"] = _TMP.name

import uvicorn  # noqa: E402

from api import jobs  # noqa: E402
from api.main import create_app  # noqa: E402
from i18n.translate import FakeTranslator  # noqa: E402
from ingest.document import tesseract_available  # noqa: E402
from pipeline.llm.fake import FakeLLM  # noqa: E402
from tests.fixtures.sample_llm import responder  # noqa: E402
from tests.test_ingest import PAGE_TEXT, render_page  # noqa: E402

FIX = Path(__file__).parent / "fixtures"
TEXT = (FIX / "sample_agreement.txt").read_text(encoding="utf-8")


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def multipart(fields: dict, files: list[tuple[str, bytes]]):
    b = uuid.uuid4().hex
    out = []
    for k, v in fields.items():
        out.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    for name, data in files:
        out.append(f'--{b}\r\nContent-Disposition: form-data; name="files"; filename="{name}"\r\n'
                   f"Content-Type: application/octet-stream\r\n\r\n".encode() + data + b"\r\n")
    out.append(f"--{b}--\r\n".encode())
    return b"".join(out), f"multipart/form-data; boundary={b}"


class TestAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app(FakeLLM(responder), FakeTranslator())
        cls.app.state.rr.rate = 1000
        port = free_port()
        cls.base = f"http://127.0.0.1:{port}"
        cls.server = uvicorn.Server(uvicorn.Config(cls.app, host="127.0.0.1", port=port, log_level="error"))
        threading.Thread(target=cls.server.run, daemon=True).start()
        for _ in range(100):
            if cls.server.started:
                break
            time.sleep(0.05)

    @classmethod
    def tearDownClass(cls):
        cls.server.should_exit = True

    def call(self, path, method="GET", body=None, ctype=None):
        req = urllib.request.Request(self.base + path, data=body, method=method,
                                     headers={"Content-Type": ctype} if ctype else {})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if r.headers.get_content_type() == "application/json" else raw)
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def submit(self, fields, files=()):
        body, ctype = multipart(fields, list(files))
        return self.call("/api/analyze", "POST", body, ctype)

    def wait(self, job_id):
        for _ in range(600):
            _, s = self.call(f"/api/jobs/{job_id}")
            if s["status"] in ("done", "failed"):
                return s
            time.sleep(0.1)
        self.fail("job did not finish")

    def uploads_left(self):
        return list(jobs.TMP_ROOT.glob("*")) if jobs.TMP_ROOT.exists() else []

    def test_text_flow_report_share_ask_delete(self):
        st, r = self.submit({"text": TEXT, "area": "bengaluru", "year": "2019", "language": "kn"})
        self.assertEqual(st, 202)
        jid = r["job_id"]
        self.assertEqual(self.wait(jid)["status"], "done")
        st, rep = self.call(f"/api/reports/{jid}?lang=en")
        flags = [f for c in rep["report"]["clauses"] for f in c["flags"]]
        self.assertEqual(len(flags), 11)
        _, kn = self.call(f"/api/reports/{jid}?lang=kn")
        self.assertEqual(kn["report"]["language"], "kn")
        st, sheet = self.call(f"/api/reports/{jid}/share")
        self.assertIn(b"Ask before signing", sheet)
        self.assertIn("[ಕನ್ನಡ]".encode(), sheet)
        st, txt = self.call(f"/api/reports/{jid}/share.txt?lang=en")
        self.assertIn(b"Clause 7:", txt)
        st, ans = self.call("/api/ask", "POST", json.dumps({"job_id": jid, "question":
                            "Can I get my deposit back in 30 days?"}).encode(), "application/json")
        self.assertEqual(st, 200)
        self.assertIn("no 30-day", ans["answer"])
        st, d = self.call(f"/api/reports/{jid}", "DELETE")
        self.assertTrue(d["deleted"])
        self.assertEqual(self.call(f"/api/reports/{jid}")[0], 404)

    @unittest.skipUnless(tesseract_available(), "Tesseract not installed")
    def test_photo_upload_boxes_and_deletion(self):
        with tempfile.TemporaryDirectory() as d:
            img = render_page(PAGE_TEXT, Path(d) / "page.png").read_bytes()
        st, r = self.submit({"area": "bengaluru", "year": "2019"}, [("page1.png", img)])
        self.assertEqual(st, 202)
        s = self.wait(r["job_id"])
        self.assertEqual(s["status"], "done", s)
        _, rep = self.call(f"/api/reports/{r['job_id']}")
        self.assertEqual(len(rep["pages"]), 1)
        self.assertTrue(rep["pages"][0]["image"])
        self.assertTrue(any(k.startswith("c") for k in rep["boxes"]))
        self.assertEqual(self.uploads_left(), [])

    def test_failed_job_still_deletes_uploads(self):
        blank = Path(tempfile.mkdtemp()) / "blank.png"
        from PIL import Image
        Image.new("RGB", (800, 1000), "white").save(blank)
        st, r = self.submit({"area": "bengaluru"}, [("blank.png", blank.read_bytes())])
        s = self.wait(r["job_id"])
        self.assertEqual(s["status"], "failed")
        err_msg = s["error"]["message"] if isinstance(s["error"], dict) else s["error"]
        if tesseract_available():
            self.assertIn("No readable", err_msg)
        else:
            self.assertIn("Tesseract", err_msg)
        self.assertEqual(self.uploads_left(), [])

    def test_rejects_bad_requests(self):
        self.assertEqual(self.submit({"area": "bengaluru"})[0], 400)
        self.assertEqual(self.submit({"text": TEXT, "area": "mars"})[0], 422)
        self.assertEqual(self.submit({"area": "bengaluru"}, [("a.exe", b"MZ")])[0], 400)
        self.assertEqual(self.submit({"area": "bengaluru"}, [(f"{i}.png", b"x") for i in range(16)])[0], 400)
        self.assertEqual(self.uploads_left(), [])

    def test_law_and_health(self):
        st, lw = self.call("/api/law/TPA-106")
        self.assertEqual(st, 200)
        self.assertEqual(lw["citation"]["title"], "Transfer of Property Act, 1882, s.106")
        self.assertEqual(self.call("/api/law/NOPE-1")[0], 404)
        st, h = self.call("/api/health")
        self.assertTrue(h["llm"]["ok"])
        self.assertEqual(h["translator"]["name"], "fake")

    def test_rate_limit(self):
        state = self.app.state.rr
        state.rate, state.hits = 2, type(state.hits)(type(state.hits[""]))
        try:
            codes = [self.submit({"text": TEXT, "area": "bengaluru"})[0] for _ in range(3)]
            self.assertEqual(codes, [202, 202, 429])
        finally:
            state.rate = 1000


if __name__ == "__main__":
    unittest.main()
