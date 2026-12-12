"""Static tests for WP-33 launch scripts, Dockerfile, docker-compose.yml, CI, and troubleshooting docs."""
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.unit
def test_run_ps1_quotes_paths():
    ps1 = (ROOT / "run.ps1").read_text(encoding="utf-8")
    sh = (ROOT / "run.sh").read_text(encoding="utf-8")

    # Quoted path handling & venv/hash caching & doctor check & degraded fallback
    assert '"$PSScriptRoot"' in ps1 or '"$root"' in ps1
    assert ".venv" in ps1 and "requirements" in ps1
    assert "pipeline.doctor" in ps1
    assert "sha256" in ps1.lower() or "get-filehash" in ps1.lower()

    assert '"$(dirname "$0")"' in sh or '"$ROOT"' in sh
    assert "pipeline.doctor" in sh
    assert "sha256" in sh.lower()


@pytest.mark.unit
def test_docker_and_ci_configs():
    df = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "python:3.11-slim" in df
    for pack in ("tesseract-ocr-eng", "tesseract-ocr-kan", "tesseract-ocr-hin", "tesseract-ocr-tel", "tesseract-ocr-tam", "tesseract-ocr-mal"):
        assert pack in df, f"Missing {pack} in Dockerfile"
    assert "requirements-translation.txt" in df
    assert "USER " in df
    assert "HEALTHCHECK" in df and "/api/health" in df

    dc = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    svcs = dc.get("services", {})
    assert "ollama" in svcs and "healthcheck" in svcs["ollama"]
    assert "ollama-pull" in svcs
    assert "app" in svcs and "depends_on" in svcs["app"]

    ci = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    jobs = ci.get("jobs", {})
    assert "windows-latest" in str(jobs.get("test", ""))
    assert "docker" in jobs


@pytest.mark.unit
def test_troubleshooting_doc_present():
    p = ROOT / "docs" / "TROUBLESHOOTING.md"
    assert p.exists()
    txt = p.read_text(encoding="utf-8").lower()
    for topic in ("brackets", "f-string", "ollama", "tesseract", "rate limit", "folder"):
        assert topic in txt, f"Missing troubleshooting topic: {topic}"
