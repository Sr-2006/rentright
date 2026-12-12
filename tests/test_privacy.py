"""Privacy tests (L5): cache defaults, delete purge, orphan sweep, strict local, no text in logs."""
import logging
import os
import time
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from api import jobs
from api.main import create_app
from i18n.translate import FakeTranslator
from pipeline.llm.cache import DiskCache
from pipeline.llm.factory import get_client
from pipeline.llm.fake import FakeLLM
from pipeline.run import Answers, analyse
from tests.fixtures.sample_llm import responder

ROOT = Path(__file__).resolve().parent.parent
TEXT = (ROOT / "tests" / "fixtures" / "sample_agreement.txt").read_text(encoding="utf-8")


@pytest.mark.privacy
def test_cache_off_by_default(monkeypatch):
    monkeypatch.delenv("LLM_CACHE", raising=False)
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen-test")
    client = get_client()
    assert client.cache is None
    env_example = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert "LLM_CACHE=off" in env_example


@pytest.mark.privacy
def test_delete_purges_cache_entries(tmp_path):
    cache_dir = tmp_path / "llm_cache"
    cache = DiskCache(cache_dir)
    llm = FakeLLM(responder, cache=cache)
    app = create_app(llm, FakeTranslator())
    client = TestClient(app)

    res = client.post("/api/analyze", data={"text": TEXT, "area": "bengaluru", "year": "2019"})
    assert res.status_code == 202
    jid = res.json()["job_id"]
    for _ in range(100):
        st = client.get(f"/api/jobs/{jid}").json()
        if st["status"] == "done":
            break
        time.sleep(0.05)
    assert st["status"] == "done"

    # Cache should have entries before delete
    cached_files = [p for p in cache_dir.rglob("*.json") if p.name != "manifest.json"]
    assert len(cached_files) > 0

    del_res = client.delete(f"/api/reports/{jid}")
    assert del_res.status_code == 200
    body = del_res.json()
    assert body["deleted"] is True
    assert body["removed"]["cache_entries"] == len(cached_files)

    remaining = [p for p in cache_dir.rglob("*.json") if p.name != "manifest.json"]
    assert remaining == []


@pytest.mark.privacy
def test_delete_removes_translations_and_previews():
    app = create_app(FakeLLM(responder), FakeTranslator())
    client = TestClient(app)
    job = app.state.rr.store.new("kn")
    job.report = analyse(TEXT, Answers(completion_year=2019), FakeLLM(responder), FakeTranslator(), "en", current_year=2026)
    job.translated["kn"] = FakeTranslator().translate_report(job.report, "kn")
    job.pages = [{"index": 0, "image": "AAAA", "ok": True, "problem": None}]
    job.boxes = {"c1": [{"page": 0, "x": 0.1, "y": 0.1, "w": 0.2, "h": 0.05}]}
    job.status = "done"

    del_res = client.delete(f"/api/reports/{job.id}")
    assert del_res.status_code == 200
    body = del_res.json()
    assert body["deleted"] is True
    assert body["removed"]["translations"] == 1
    assert body["removed"]["pages"] == 1
    assert body["removed"]["boxes"] == 1
    assert app.state.rr.store.get(job.id) is None


@pytest.mark.privacy
def test_orphan_tempdirs_swept_at_startup(tmp_path, monkeypatch):
    tmp_root = tmp_path / "rr-uploads"
    tmp_root.mkdir(parents=True)
    old_dir = tmp_root / "old_orphan"
    old_dir.mkdir()
    (old_dir / "leak.txt").write_text("old", encoding="utf-8")
    old_ts = time.time() - 7200  # 2 hours ago
    os.utime(old_dir, (old_ts, old_ts))

    fresh_dir = tmp_root / "fresh_dir"
    fresh_dir.mkdir()

    monkeypatch.setattr(jobs, "TMP_ROOT", tmp_root)
    create_app(FakeLLM(responder), FakeTranslator())
    assert not old_dir.exists()
    assert fresh_dir.exists()


@pytest.mark.privacy
def test_no_agreement_text_in_cache_dir_when_cache_off(tmp_path, monkeypatch):
    monkeypatch.delenv("LLM_CACHE", raising=False)
    cache_dir = ROOT / ".cache" / "llm"
    app = create_app(FakeLLM(responder, cache=None), FakeTranslator())
    client = TestClient(app)
    marker = "UNIQUE_MARKER_AGREEMENT_CLAUSE_XYZ_987"
    text = TEXT + f"\n\n18. {marker} applies to these premises."
    res = client.post("/api/analyze", data={"text": text, "area": "bengaluru", "year": "2019"})
    assert res.status_code == 202
    jid = res.json()["job_id"]
    for _ in range(100):
        st = client.get(f"/api/jobs/{jid}").json()
        if st["status"] == "done":
            break
        time.sleep(0.05)
    assert st["status"] == "done"
    if cache_dir.exists():
        for p in cache_dir.rglob("*"):
            if p.is_file():
                assert marker not in p.read_text(encoding="utf-8", errors="ignore")


@pytest.mark.privacy
def test_strict_local_refuses_gemini(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.delenv("RENTRIGHT_STRICT_LOCAL", raising=False)
    with pytest.raises(RuntimeError, match="RENTRIGHT_STRICT_LOCAL"):
        create_app()


@pytest.mark.privacy
def test_cloud_provider_banner_in_report(monkeypatch):
    class CloudFakeLLM(FakeLLM):
        provider = "gemini"

    monkeypatch.setenv("RENTRIGHT_STRICT_LOCAL", "0")
    rep = analyse(TEXT, Answers(completion_year=2019), CloudFakeLLM(responder), FakeTranslator(), "en", current_year=2026)
    combined = " ".join(rep.problems).lower()
    assert "text left this laptop (masked)" in combined


@pytest.mark.privacy
def test_logs_never_contain_clause_text(caplog):
    unique_agreement = (
        "RENTAL AGREEMENT\n"
        "BETWEEN Mr. Canary Landlord AND Mr. Canary Tenant.\n\n"
        "1. The tenant shall store the canary_xylophone_quartet_99 inside the utility shed.\n\n"
        "2. Monthly rent shall be Rs. 25,000/- payable by the 5th of every month.\n"
    )
    with caplog.at_level(logging.DEBUG):
        analyse(unique_agreement, Answers(completion_year=2019), FakeLLM(responder), FakeTranslator(), "en", current_year=2026)
    log_text = caplog.text
    clause_body = "canary_xylophone_quartet_99 inside the utility shed"
    for i in range(len(clause_body) - 11):
        window = clause_body[i:i + 12]
        assert window not in log_text, f"Clause window {window!r} leaked into logs"
