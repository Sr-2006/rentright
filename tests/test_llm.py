import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import ClassVar

from pydantic import BaseModel

from pipeline.llm import LLMUnavailable, NeedsManualReview, UnmaskedInputError
from pipeline.llm.base import BaseLLM
from pipeline.llm.cache import DiskCache
from pipeline.llm.factory import get_client
from pipeline.llm.fake import FakeLLM
from pipeline.llm.ollama import OllamaClient
from pipeline.masking import mask

FIX = Path(__file__).parent / "fixtures"


class Out(BaseModel):
    answer: str
    n: int


class TestMasking(unittest.TestCase):
    def test_sample_preamble_masked(self):
        text = (FIX / "sample_agreement.txt").read_text(encoding="utf-8")
        m = mask(text)
        exp = json.loads((FIX / "sample_expected.json").read_text(encoding="utf-8"))
        for secret in exp["expected_masking"]:
            self.assertNotIn(secret, m.text)
        self.assertIn("[LANDLORD]", m.text)
        self.assertIn("[TENANT]", m.text)
        self.assertIn("[AADHAAR]", m.text)

    def test_offsets_map_back(self):
        text = "Call Mr. Anil Rao, the Lessee, on 9876543210 about clause 3."
        m = mask(text)
        i = m.text.index("about")
        self.assertEqual(text[m.to_original(i):m.to_original(i) + 5], "about")
        self.assertEqual(m.to_original(0), 0)

    def test_amounts_not_masked(self):
        m = mask("Rent Rs. 25,000/- and deposit Rs. 2,50,000/-")
        self.assertIn("25,000", m.text)
        self.assertIn("2,50,000", m.text)


class TestBaseClient(unittest.TestCase):
    def test_refuses_unmasked_input(self):
        llm = FakeLLM({"p": {"answer": "x", "n": 1}})
        with self.assertRaises(UnmaskedInputError):
            llm.generate_json("p", "1", "sys", "Aadhaar 9999 8888 7777", Out)
        self.assertEqual(llm.prompts, [])

    def test_retries_once_on_invalid_json(self):
        answers = iter(["not json", {"answer": "ok", "n": 2}])
        llm = FakeLLM(lambda pid, user: next(answers))
        self.assertEqual(llm.generate_json("p", "1", "sys", "hello", Out).n, 2)
        self.assertEqual(len(llm.prompts), 2)

    def test_needs_manual_review_after_two_failures(self):
        llm = FakeLLM(lambda pid, user: {"answer": "x"})
        with self.assertRaises(NeedsManualReview):
            llm.generate_json("p", "1", "sys", "hello", Out)

    def test_strips_code_fences(self):
        llm = FakeLLM(lambda pid, user: '```json\n{"answer": "a", "n": 3}\n```')
        self.assertEqual(llm.generate_json("p", "1", "sys", "hi", Out).n, 3)

    def test_cache_hit_skips_model(self):
        with tempfile.TemporaryDirectory() as d:
            llm = FakeLLM({"p": {"answer": "a", "n": 1}}, cache=DiskCache(Path(d)))
            llm.generate_json("p", "1", "sys", "same", Out)
            llm.generate_json("p", "1", "sys", "same", Out)
            self.assertEqual(len(llm.prompts), 1)
            llm.generate_json("p", "2", "sys", "same", Out)  # new prompt version -> miss
            self.assertEqual(len(llm.prompts), 2)


class _FakeOllama(BaseHTTPRequestHandler):
    last_body: ClassVar[dict] = {}

    def do_GET(self):
        if self.path == "/api/ps":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"models": [{"name": "qwen2.5:3b", "size": 2_000_000_000, "size_vram": 2_000_000_000}]}).encode())
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _FakeOllama.last_body = body
        if body["model"] == "missing":
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b'{"error":"model not found"}')
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"message": {"content": '{"answer": "hi", "n": 7}'}}).encode())

    def log_message(self, *a):
        pass


class TestOllama(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = HTTPServer(("127.0.0.1", 0), _FakeOllama)
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def test_request_shape_and_parse(self):
        c = OllamaClient("qwen-test", self.url, num_ctx=4096)
        self.assertEqual(c.generate_json("p", "1", "sys", "hello", Out).n, 7)
        b = _FakeOllama.last_body
        self.assertEqual(b["options"], {"temperature": 0, "num_ctx": 4096})
        self.assertFalse(b["stream"])
        self.assertEqual(b["format"]["title"], "Out")
        self.assertIn("JSON schema", b["messages"][0]["content"])

    def test_missing_model_message(self):
        c = OllamaClient("missing", self.url)
        with self.assertRaises(LLMUnavailable) as ctx:
            c.generate_json("p", "1", "sys", "hello", Out)
        self.assertIn("ollama pull missing", str(ctx.exception))

    def test_not_running(self):
        c = OllamaClient("x", "http://127.0.0.1:9", timeout_s=2)
        with self.assertRaises(LLMUnavailable) as ctx:
            c.generate_json("p", "1", "sys", "hello", Out)
        self.assertIn("not running", str(ctx.exception))

    def test_model_required(self):
        with self.assertRaises(LLMUnavailable):
            OllamaClient("", self.url)

    def test_prompt_tuned_options_and_ps(self):
        c = OllamaClient("qwen2.5:3b", self.url, num_ctx=4096)
        self.assertEqual(c.generate_json("judge", "1", "sys", "hello", Out).n, 7)
        b = _FakeOllama.last_body
        self.assertEqual(b["options"]["num_ctx"], 3072)
        self.assertIn("num_predict", b["options"])
        self.assertEqual(b.get("keep_alive"), "10m")
        self.assertEqual(len(c.ps()), 1)

    def test_stop_signal_cancels_retry_sleep(self):
        from pipeline.llm.base import TransientError
        from pipeline.runtime import STOP_CHECK, JobCancelled

        stopped = {"v": False}
        tok = STOP_CHECK.set(lambda: "cancelled" if stopped["v"] else None)

        class _FlakyLLM(BaseLLM):
            provider = "flaky"

            def _complete(self, system: str, user: str, schema: dict) -> str:
                stopped["v"] = True
                raise TransientError("timeout")

        llm = _FlakyLLM("x", retry_budget_s=60)
        try:
            with self.assertRaises(JobCancelled):
                llm.generate_json("judge", "1", "sys", "hello", Out)
        finally:
            STOP_CHECK.reset(tok)


class TestFactory(unittest.TestCase):
    def test_unknown_provider(self):
        with self.assertRaises(LLMUnavailable):
            get_client("nope")

    def test_gemini_needs_key(self):
        with self.assertRaises(LLMUnavailable):
            get_client("gemini")


if __name__ == "__main__":
    unittest.main()
