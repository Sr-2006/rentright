"""Job runtime tests (L6): timeouts, cancel, queue limit, progress, ETA, partial report."""
import time

import pytest
from pydantic import BaseModel
from starlette.testclient import TestClient

from api.main import create_app
from i18n.translate import FakeTranslator
from pipeline.llm import LLMUnavailable, TransientError
from pipeline.llm.fake import FakeLLM
from pipeline.run import Answers, analyse
from tests.fixtures.sample_llm import responder
from tests.test_api import TEXT


class _SlowPerCallLLM(FakeLLM):
    def __init__(self, delay_s: float = 0.6):
        super().__init__(responder)
        self.delay_s = delay_s

    def generate_json(self, prompt_id, prompt_version, system, user, schema):
        time.sleep(self.delay_s)
        return super().generate_json(prompt_id, prompt_version, system, user, schema)


class _AlwaysTransientLLM(FakeLLM):
    def __init__(self):
        super().__init__(responder)

    def _complete(self, system, user, schema):
        raise TransientError("simulated transient failure")


@pytest.mark.resilience
def test_timeout_marks_failed_and_frees_worker(monkeypatch):
    monkeypatch.setenv("JOB_TIMEOUT_S", "1")
    app = create_app(_SlowPerCallLLM(0.7), FakeTranslator())
    client = TestClient(app)

    res = client.post("/api/analyze", data={"text": TEXT, "area": "bengaluru", "year": "2019"})
    assert res.status_code == 202
    jid = res.json()["job_id"]

    deadline = time.monotonic() + 8.0
    st = {}
    while time.monotonic() < deadline:
        st = client.get(f"/api/jobs/{jid}").json()
        if st["status"] in ("failed", "done"):
            break
        time.sleep(0.1)

    assert st["status"] == "failed"
    assert st["error"]["code"] == "job_timeout"

    # Worker must be free for a subsequent fast job
    app.state.rr._llm = FakeLLM(responder)
    monkeypatch.setenv("JOB_TIMEOUT_S", "60")
    res2 = client.post("/api/analyze", data={"text": TEXT, "area": "bengaluru", "year": "2019"})
    assert res2.status_code == 202
    jid2 = res2.json()["job_id"]
    for _ in range(100):
        st2 = client.get(f"/api/jobs/{jid2}").json()
        if st2["status"] == "done":
            break
        time.sleep(0.05)
    assert st2["status"] == "done"


@pytest.mark.resilience
def test_cancel_stops_pipeline_and_purges():
    app = create_app(_SlowPerCallLLM(0.4), FakeTranslator())
    client = TestClient(app)

    res = client.post("/api/analyze", data={"text": TEXT, "area": "bengaluru", "year": "2019"})
    assert res.status_code == 202
    jid = res.json()["job_id"]
    time.sleep(0.2)

    cancel_res = client.post(f"/api/jobs/{jid}/cancel")
    assert cancel_res.status_code == 200
    assert cancel_res.json()["status"] == "cancelled"

    for _ in range(50):
        st = client.get(f"/api/jobs/{jid}").json()
        if st["status"] == "cancelled":
            break
        time.sleep(0.05)
    assert st["status"] == "cancelled"
    job = app.state.rr.store.get(jid)
    assert job is not None
    assert job.pages == []


@pytest.mark.resilience
def test_queue_position_and_limit():
    app = create_app(_SlowPerCallLLM(0.5), FakeTranslator())
    app.state.rr.rate = 0
    client = TestClient(app)

    # First job starts running on the 1-worker pool
    r0 = client.post("/api/analyze", data={"text": TEXT, "area": "bengaluru", "year": "2019"})
    assert r0.status_code == 202
    time.sleep(0.1)

    queued_ids = []
    for _ in range(5):
        rk = client.post("/api/analyze", data={"text": TEXT, "area": "bengaluru", "year": "2019"})
        assert rk.status_code == 202
        queued_ids.append(rk.json()["job_id"])

    # Sixth queued job exceeds queue limit of 5
    r_full = client.post("/api/analyze", data={"text": TEXT, "area": "bengaluru", "year": "2019"})
    assert r_full.status_code == 429
    assert r_full.json()["error"]["code"] == "queue_full"

    # Check queue positions while queued
    positions = [client.get(f"/api/jobs/{qid}").json()["queue_position"] for qid in queued_ids]
    assert positions == sorted(positions)
    assert positions[0] >= 1

    # Cancel all to unblock quickly
    for qid in [r0.json()["job_id"], *queued_ids]:
        client.post(f"/api/jobs/{qid}/cancel")


@pytest.mark.unit
def test_progress_monotonic_and_reaches_total():
    events: list[tuple[str, int, int]] = []

    def on_progress(stage: str, done: int, total: int):
        events.append((stage, done, total))

    analyse(TEXT, Answers(completion_year=2019), FakeLLM(responder), FakeTranslator(), "en",
            on_progress=on_progress, current_year=2026)
    assert events
    done_vals = [d for _, d, t in events if t > 0]
    assert done_vals == sorted(done_vals), f"Progress went backwards: {done_vals}"
    last_stage, last_done, last_total = events[-1]
    assert last_stage == "done"
    assert last_done == last_total and last_total > 0


@pytest.mark.resilience
def test_eta_null_until_three_units():
    app = create_app(_SlowPerCallLLM(0.15), FakeTranslator())
    client = TestClient(app)
    job = app.state.rr.store.new("en")
    job.status = "running"
    job.started_at = time.time() - 1.0
    job.progress_done = 2
    job.progress_total = 10
    job.unit_times = [0.2, 0.2]

    st2 = client.get(f"/api/jobs/{job.id}").json()
    assert st2["eta_s"] is None

    job.progress_done = 3
    job.unit_times.append(0.2)
    st3 = client.get(f"/api/jobs/{job.id}").json()
    assert st3["eta_s"] is not None and st3["eta_s"] > 0


@pytest.mark.resilience
def test_partial_report_has_no_llm_flags():
    partials = []
    analyse(TEXT, Answers(completion_year=2019), FakeLLM(responder), FakeTranslator(), "en",
            on_partial=partials.append, current_year=2026)
    assert len(partials) == 1
    p = partials[0]
    assert p.partial is True
    llm_flags = [f for c in p.clauses for f in c.flags if f.source == "llm"]
    assert llm_flags == []
    assert any(c.flags for c in p.clauses), "Expected deterministic rule flags in partial report"

    # Also verify GET /api/reports/{id}?partial=1 while running
    app = create_app(_SlowPerCallLLM(0.2), FakeTranslator())
    client = TestClient(app)
    job = app.state.rr.store.new("en")
    job.status = "running"
    job.partial_report = p
    res = client.get(f"/api/reports/{job.id}?partial=1")
    assert res.status_code == 200
    body = res.json()
    assert body["partial"] is True
    assert body["report"]["partial"] is True


@pytest.mark.resilience
def test_call_retry_budget_capped(monkeypatch):
    class Out(BaseModel):
        ok: bool

    llm = _AlwaysTransientLLM()
    llm.retry_budget_s = 0.5
    monkeypatch.setattr("pipeline.llm.base.time.sleep", lambda s: time.sleep(min(s, 0.2)))
    t0 = time.monotonic()
    with pytest.raises(LLMUnavailable):
        llm.generate_json("p", "1", "sys", "hello", Out)
    elapsed = time.monotonic() - t0
    assert elapsed < 2.0
