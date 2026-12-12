"""Concurrency and rate-limit tests (L6 / F-03)."""
import time

import pytest
from starlette.testclient import TestClient

from api.main import create_app
from i18n.translate import FakeTranslator
from pipeline.llm.fake import FakeLLM
from pipeline.run import Answers, analyse
from tests.fixtures.sample_llm import responder
from tests.test_api import TEXT


class _SlowAskLLM(FakeLLM):
    def __init__(self, delay_s: float = 1.5):
        super().__init__(self._resp)
        self.delay_s = delay_s

    @staticmethod
    def _resp(prompt_id: str, user: str):
        if prompt_id == "ask":
            return {"answer": "Rent is Rs 25,000 per month.", "answerable": True, "evidence": [], "citations": []}
        return responder(prompt_id, user)

    def generate_json(self, prompt_id, prompt_version, system, user, schema):
        if prompt_id == "ask":
            time.sleep(self.delay_s)
        return super().generate_json(prompt_id, prompt_version, system, user, schema)


class _SlowTranslator(FakeTranslator):
    def __init__(self, delay_s: float = 1.5):
        super().__init__()
        self.delay_s = delay_s

    def translate_report(self, report, target_lang):
        time.sleep(self.delay_s)
        return super().translate_report(report, target_lang)


def _seed_done_job(app) -> str:
    job = app.state.rr.store.new("en")
    job.report = analyse(TEXT, Answers(completion_year=2019), FakeLLM(responder), FakeTranslator(), "en", current_year=2026)
    job.status = "done"
    job.stage = "done"
    return job.id


@pytest.mark.resilience
def test_status_polling_not_blocked_by_slow_ask():
    import concurrent.futures

    app = create_app(_SlowAskLLM(1.5), FakeTranslator())
    client = TestClient(app)
    jid = _seed_done_job(app)

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        ask_fut = pool.submit(client.post, "/api/ask", json={"job_id": jid, "question": "What is rent?"})
        time.sleep(0.15)
        t0 = time.monotonic()
        st = client.get(f"/api/jobs/{jid}")
        elapsed = time.monotonic() - t0
        ask_res = ask_fut.result(timeout=10)

    assert ask_res.status_code == 200
    assert st.status_code == 200
    assert elapsed < 0.5, f"status polling blocked for {elapsed:.2f}s"


@pytest.mark.resilience
def test_status_polling_not_blocked_by_on_demand_translation():
    import concurrent.futures

    app = create_app(FakeLLM(responder), _SlowTranslator(1.5))
    client = TestClient(app)
    jid = _seed_done_job(app)

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        rep_fut = pool.submit(client.get, f"/api/reports/{jid}?lang=kn")
        time.sleep(0.15)
        t0 = time.monotonic()
        st = client.get(f"/api/jobs/{jid}")
        elapsed = time.monotonic() - t0
        rep_res = rep_fut.result(timeout=10)

    assert rep_res.status_code == 200
    assert st.status_code == 200
    assert elapsed < 0.5, f"status polling blocked by translation for {elapsed:.2f}s"


@pytest.mark.api
def test_rate_limit_retry_after_header():
    app = create_app(FakeLLM(responder), FakeTranslator())
    app.state.rr.rate = 2
    client = TestClient(app)
    for _ in range(2):
        res = client.post("/api/analyze", data={"text": TEXT, "area": "bengaluru"})
        assert res.status_code == 202
    res3 = client.post("/api/analyze", data={"text": TEXT, "area": "bengaluru"})
    assert res3.status_code == 429
    assert "Retry-After" in res3.headers
    assert int(res3.headers["Retry-After"]) >= 1
    assert res3.json()["error"]["code"] == "rate_limited"


@pytest.mark.api
def test_rate_limit_zero_disables(monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_PER_HOUR", "0")
    app = create_app(FakeLLM(responder), FakeTranslator())
    client = TestClient(app)
    for _ in range(5):
        res = client.post("/api/analyze", data={"text": TEXT, "area": "bengaluru"})
        assert res.status_code == 202
