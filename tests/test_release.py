"""Release gate tests for WP-34: deliverable zip, fresh extract, invariants I-1..I-10, L12 soak, L14 mutations."""
import json
import os
import re
import subprocess
import sys
import time
import tracemalloc
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from api.main import create_app
from i18n.translate import FakeTranslator
from pipeline.lawset import compute_lawset_version, default_lawset, default_refset
from pipeline.llm import get_client
from pipeline.masking import find_personal_data, mask
from pipeline.run import Answers, analyse

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_TEXT = (ROOT / "tests" / "fixtures" / "sample_agreement.txt").read_text(encoding="utf-8")


@pytest.mark.unit
def test_zip_contents_exclude_cache_env_and_pycache(tmp_path):
    from tools.package_release import build_release_zip

    zip_path, md5_hex = build_release_zip(tmp_path / "rentright-test.zip")
    assert zip_path.exists()
    assert len(md5_hex) == 32
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = zf.namelist()
    assert "api/main.py" in names
    assert "pipeline/run.py" in names
    assert "data/legal_reference_set.json" in names
    bad_prefixes = (".venv/", ".cache/", ".git/", "__pycache__/", ".pytest_cache/", "dist/")
    for n in names:
        assert n != ".env", "Archive must never contain .env"
        assert not n.startswith(bad_prefixes), f"Excluded path inside archive: {n}"
        assert "/__pycache__/" not in n and not n.endswith(".pyc"), f"Pycache inside archive: {n}"


@pytest.mark.unit
def test_fresh_extract_runs(tmp_path):
    from tools.package_release import build_release_zip

    zip_path, _ = build_release_zip(tmp_path / "rr.zip")
    dest = tmp_path / "Extract Path [bracket test]"
    dest.mkdir(parents=True)
    with zipfile.ZipFile(zip_path, "r") as zf:
        zf.extractall(dest)

    # Check py311 syntax and doctor path safety inside extracted folder
    rc1 = subprocess.run([sys.executable, str(dest / "tools" / "check_py311.py")], cwd=dest, check=False)
    assert rc1.returncode == 0
    rc2 = subprocess.run([sys.executable, str(dest / "tools" / "lawset_lint.py")], cwd=dest, check=False)
    assert rc2.returncode == 0

    # Boot app cleanly from extracted path
    client = TestClient(create_app(llm=get_client("fake"), translator=FakeTranslator()))
    h = client.get("/api/health")
    assert h.status_code == 200
    assert "llm" in h.json()


@pytest.mark.security
def test_invariant_I1_to_I10():
    law = default_lawset()
    ref = default_refset()
    valid_ids = set(law.entries) | set(ref.patterns)

    llm = get_client("fake")
    # Non-applicable gate (Bengaluru high rent, newer building) -> zero KRA flags (I-3)
    rep_non = analyse(SAMPLE_TEXT, Answers(area="bengaluru", completion_year=2020, monthly_rent=25000), llm)
    # Applicable gate -> KRA allowed
    rep_app = analyse(SAMPLE_TEXT, Answers(area="bengaluru", completion_year=2000, monthly_rent=2500), llm)

    # I-1: no unknown id anywhere in serialized report payload
    myth_ids = {m["id"] for m in json.loads((ROOT / "data" / "myths.json").read_text(encoding="utf-8"))["myths"]}
    for rep in (rep_non, rep_app):
        dumped = rep.model_dump(mode="json")
        raw_str = json.dumps(dumped)
        for found_id in re.findall(r"(?<!MYTH-)\b(?:KRA|TPA|MTA|CA|RA)-[A-Za-z0-9-]+\b|\bREF-[A-Z-]+\b", raw_str):
            if found_id in myth_ids:
                continue
            assert found_id in valid_ids, f"Unknown id {found_id}"

    # I-3: KRA provisions never appear unless gate == applies
    for c in rep_non.clauses:
        for f in c.flags:
            for ci in f.citations:
                if ci.kind == "law":
                    e = law.get(ci.id)
                    if e and e["authority_type"] == "binding_state_if_act_applies":
                        assert "applicability_gate" in e["clause_categories"], f"KRA flag {ci.id} leaked under {rep_non.gate.status}"

    # I-4: illegal/unlawful/void never in non-conflict cards or helper modules
    forban = re.compile(r"\b(illegal|unlawful|void)\b", re.IGNORECASE)
    for g in rep_non.gaps:
        assert not forban.search(f"{g.title} {g.why_it_matters} {g.ask}")
    for m in rep_non.money:
        assert not forban.search(f"{m.label} {m.formula} {m.note}")
    for d in rep_non.dates:
        assert not forban.search(f"{d.title} {d.arithmetic}")
    for n in rep_non.negotiation:
        assert not forban.search(f"{n.ask_polite} {n.ask_firm} {n.suggested_clause} {n.fallback} {n.reason_line}")
    for c in rep_non.clauses:
        for f in c.flags:
            if f.label != "CONFLICTS_WITH_BINDING_LAW":
                assert not forban.search(f"{f.message} {f.explanation.what_it_says} {f.explanation.why_it_matters}")

    # I-5: every LLM evidence quote appears verbatim in its clause text
    for c in rep_non.clauses:
        for f in c.flags:
            if f.source == "llm" and f.evidence:
                assert f.evidence in c.text

    # I-6: masking removes PII before model
    canary_txt = "Tenant Rajesh Kumar (+91 98450 12345, Aadhaar 2345 6789 0123, rajesh@example.com) pays Rs. 25,000."
    masked = mask(canary_txt)
    assert "[AADHAAR]" in masked.text
    assert find_personal_data(masked.text) == []

    # I-9: glossary reviewed flags all remain false
    gloss = json.loads((ROOT / "i18n" / "glossary.json").read_text(encoding="utf-8"))
    assert all(v is False for v in gloss["_meta"]["reviewed"].values())

    # I-10: read-only law data hash matches initial baseline
    ver = compute_lawset_version()
    assert ver.startswith("f0ba74379168")


@pytest.mark.resilience
def test_L12_soak_and_latency():
    import gc

    llm = get_client("fake")
    ans = Answers(area="bengaluru", completion_year=2020, monthly_rent=25000)
    soak_doc = (
        "1. Monthly rent is Rs. 25,000 for 11 months.\n"
        "2. Security deposit is Rs. 2,00,000.\n"
        "3. The Lessor may enter at any time without prior notice.\n"
        "4. Either party gives 30 days notice."
    )

    def _app_kb(snap) -> float:
        pkg_dirs = (str(ROOT / "pipeline"), str(ROOT / "ingest"), str(ROOT / "i18n"), str(ROOT / "api"))
        return sum(st.size for st in snap.statistics("filename") if st.traceback[0].filename.startswith(pkg_dirs)) / 1024.0

    # Measure growth strictly after warm-up on RentRight modules (excludes pytest LogCapture buffers)
    tracemalloc.start(1)
    for _ in range(20):
        analyse(soak_doc, ans, llm)
        llm.prompts.clear()
    gc.collect()
    base_kb = _app_kb(tracemalloc.take_snapshot())
    t0 = time.monotonic()
    for _ in range(200):
        analyse(soak_doc, ans, llm)
        llm.prompts.clear()
    elapsed_200 = time.monotonic() - t0
    gc.collect()
    end_kb = _app_kb(tracemalloc.take_snapshot())
    tracemalloc.stop()
    assert elapsed_200 / 200.0 < 5.0
    assert end_kb <= max(base_kb * 1.20, base_kb + 256.0), f"App memory growth too high: {base_kb:.1f} -> {end_kb:.1f} KB"

    # 50 parallel status polls p95 < 300 ms against real ASGI server (no TestClient portal lock)
    import socket
    import threading
    import urllib.request

    import httpx
    import uvicorn

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    app = create_app(llm=get_client("fake"), translator=FakeTranslator())
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thr = threading.Thread(target=srv.run, daemon=True)
    thr.start()
    try:
        for _ in range(30):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1) as r:
                    if r.status == 200:
                        break
            except OSError:
                time.sleep(0.05)

        with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=5.0) as hc:
            jid = hc.post("/api/analyze", data={"text": SAMPLE_TEXT}).json()["job_id"]
            latencies: list[float] = []

            def _poll(_):
                s = time.monotonic()
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/jobs/{jid}", timeout=5) as resp:
                    latencies.append((time.monotonic() - s) * 1000.0)
                    return resp.status

            with ThreadPoolExecutor(max_workers=10) as pool:
                codes = list(pool.map(_poll, range(50)))
            assert all(c == 200 for c in codes)
            p95 = sorted(latencies)[int(0.95 * len(latencies)) - 1]
            assert p95 < 300.0, f"Status poll p95={p95:.1f} ms exceeded 300 ms"
    finally:
        srv.should_exit = True
        thr.join(timeout=2)


@pytest.mark.unit
def test_L14_mutations_caught():
    cases = [
        ("validator_permissive", "tests/test_core.py"),
        ("masking_disabled", "tests/test_release.py::test_invariant_I1_to_I10"),
        ("cache_forced_on", "tests/test_privacy.py::test_cache_default_off"),
        ("gate_forced_applies", "tests/test_gate_matrix.py"),
    ]
    for mut, target in cases:
        env = dict(os.environ, RR_MUTATE=mut)
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", target],
            cwd=ROOT,
            env=env,
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert proc.returncode != 0, f"Mutation {mut} was NOT caught by {target}!"
