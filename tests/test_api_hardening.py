"""API contract and input validation tests (L3)."""
import pytest
from starlette.testclient import TestClient

from api import jobs
from api.main import create_app
from i18n.translate import FakeTranslator
from pipeline.llm.fake import FakeLLM
from pipeline.run import Answers, analyse
from tests.fixtures.sample_llm import responder
from tests.test_api import TEXT


def _ask_responder(prompt_id: str, user: str):
    if prompt_id == "ask":
        return {"answer": "Rent is Rs 25,000 per month.", "answerable": True, "evidence": [], "citations": []}
    return responder(prompt_id, user)


def _make_done_job(app) -> str:
    job = app.state.rr.store.new("en")
    job.report = analyse(TEXT, Answers(completion_year=2019), FakeLLM(responder), FakeTranslator(), "en", current_year=2026)
    job.status = "done"
    job.stage = "done"
    return job.id


@pytest.mark.api
def test_ask_bad_json_is_400():
    app = create_app(FakeLLM(responder), FakeTranslator())
    client = TestClient(app)
    res = client.post("/api/ask", content=b"not json", headers={"Content-Type": "application/json"})
    assert res.status_code == 400
    body = res.json()
    assert body["error"]["code"] == "invalid_json"
    assert isinstance(body["error"]["message"], str)


@pytest.mark.api
def test_ask_unknown_lang_is_400():
    app = create_app(FakeLLM(responder), FakeTranslator())
    client = TestClient(app)
    jid = _make_done_job(client.app)
    res = client.post("/api/ask", json={"job_id": jid, "question": "Is deposit capped?", "lang": "xx"})
    assert res.status_code == 400
    body = res.json()
    assert body["error"]["code"]
    assert body["error"].get("field") == "lang"


@pytest.mark.api
def test_ask_long_question_is_400():
    app = create_app(FakeLLM(responder), FakeTranslator())
    client = TestClient(app)
    jid = _make_done_job(client.app)
    res = client.post("/api/ask", json={"job_id": jid, "question": "x" * 501, "lang": "en"})
    assert res.status_code == 400
    assert res.json()["error"].get("field") == "question"


@pytest.mark.api
def test_ask_question_cap_per_job():
    app = create_app(FakeLLM(_ask_responder), FakeTranslator())
    app.state.rr.rate = 0  # disable IP rate limit for this test
    client = TestClient(app)
    jid = _make_done_job(client.app)
    for i in range(20):
        res = client.post("/api/ask", json={"job_id": jid, "question": f"Question {i}?", "lang": "en"})
        assert res.status_code == 200, res.text
    res21 = client.post("/api/ask", json={"job_id": jid, "question": "Question 21?", "lang": "en"})
    assert res21.status_code == 429
    assert res21.json()["error"]["code"]


@pytest.mark.api
def test_rent_abc_is_422_with_field():
    app = create_app(FakeLLM(responder), FakeTranslator())
    client = TestClient(app)
    res = client.post("/api/analyze", data={"text": TEXT, "area": "bengaluru", "rent": "abc"})
    assert res.status_code == 422
    body = res.json()
    assert body["error"]["code"]
    assert body["error"].get("field") == "rent"


@pytest.mark.api
@pytest.mark.parametrize("bad_rent", ["inf", "-inf", "nan", "NaN", "-500", "100", "1e999", "99999999"])
def test_rent_inf_nan_negative_are_422(bad_rent):
    app = create_app(FakeLLM(responder), FakeTranslator())
    client = TestClient(app)
    res = client.post("/api/analyze", data={"text": TEXT, "area": "bengaluru", "rent": bad_rent})
    assert res.status_code == 422
    assert res.json()["error"].get("field") == "rent"


@pytest.mark.api
@pytest.mark.parametrize("bad_year", ["1800", "99999", "abc"])
def test_year_out_of_range_is_422(bad_year):
    app = create_app(FakeLLM(responder), FakeTranslator())
    client = TestClient(app)
    res = client.post("/api/analyze", data={"text": TEXT, "area": "bengaluru", "year": bad_year})
    assert res.status_code == 422
    assert res.json()["error"].get("field") == "year"


@pytest.mark.api
def test_rent_accepts_indian_formats():
    app = create_app(FakeLLM(responder), FakeTranslator())
    client = TestClient(app)
    for good in ("25,000", "Rs 25000", "25000/-", "₹25,000"):
        res = client.post("/api/analyze", data={"text": TEXT, "area": "bengaluru", "rent": good})
        assert res.status_code == 202, f"{good!r}: {res.text}"


@pytest.mark.api
@pytest.mark.parametrize(
    ("method", "path", "kwargs"),
    [
        ("POST", "/api/analyze", {"data": {"area": "bengaluru"}}),
        ("POST", "/api/analyze", {"data": {"text": TEXT, "area": "mars"}}),
        ("POST", "/api/analyze", {"data": {"text": TEXT, "area": "bengaluru", "rent": "abc"}}),
        ("GET", "/api/jobs/nonexistent", {}),
        ("GET", "/api/reports/nonexistent", {}),
        ("GET", "/api/reports/nonexistent/share?lang=bad", {}),
        ("GET", "/api/law/NO-SUCH-ID", {}),
        ("POST", "/api/ask", {"content": b"bad", "headers": {"Content-Type": "application/json"}}),
        ("POST", "/api/ask", {"json": {"job_id": "bad", "question": "hi"}}),
    ],
)
def test_every_error_has_code_message(method, path, kwargs):
    app = create_app(FakeLLM(responder), FakeTranslator())
    client = TestClient(app)
    res = client.request(method, path, **kwargs)
    assert res.status_code >= 400
    body = res.json()
    assert isinstance(body.get("error"), dict), body
    assert isinstance(body["error"].get("code"), str) and body["error"]["code"]
    assert isinstance(body["error"].get("message"), str) and body["error"]["message"]


@pytest.mark.api
def test_no_python_exception_text_in_any_error():
    app = create_app(FakeLLM(responder), FakeTranslator())
    client = TestClient(app)
    responses = [
        client.post("/api/analyze", data={"text": TEXT, "area": "bengaluru", "rent": "abc"}),
        client.post("/api/analyze", data={"text": TEXT, "area": "bengaluru", "year": "xyz"}),
        client.post("/api/ask", content=b"{bad", headers={"Content-Type": "application/json"}),
        client.post("/api/ask", json={"job_id": "0" * 32, "question": "hi"}),
        client.get("/api/law/NOPE"),
    ]
    forbidden = ("Traceback", "could not convert", "KeyError", "ValueError", "TypeError")
    for res in responses:
        for word in forbidden:
            assert word not in res.text, f"Leaked {word!r} in {res.text}"


@pytest.mark.api
def test_zero_byte_and_oversize_uploads_rejected_and_tempdir_cleaned():
    app = create_app(FakeLLM(responder), FakeTranslator())
    client = TestClient(app)

    # Zero-byte upload
    res0 = client.post(
        "/api/analyze",
        data={"area": "bengaluru"},
        files=[("files", ("empty.png", b"", "image/png"))],
    )
    assert res0.status_code == 400
    assert list(jobs.TMP_ROOT.glob("*")) == [] if jobs.TMP_ROOT.exists() else True

    # Bad filename with path traversal / control char
    res_bad_name = client.post(
        "/api/analyze",
        data={"area": "bengaluru"},
        files=[("files", ("../evil.png", b"data", "image/png"))],
    )
    assert res_bad_name.status_code == 400
    assert list(jobs.TMP_ROOT.glob("*")) == [] if jobs.TMP_ROOT.exists() else True

    # Oversize upload (>20 MB)
    big = b"x" * (20 * 1024 * 1024 + 10)
    res_big = client.post(
        "/api/analyze",
        data={"area": "bengaluru"},
        files=[("files", ("big.pdf", big, "application/pdf"))],
    )
    assert res_big.status_code == 413
    assert list(jobs.TMP_ROOT.glob("*")) == [] if jobs.TMP_ROOT.exists() else True
