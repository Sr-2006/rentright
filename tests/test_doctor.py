"""Tests for WP-33 environment diagnostic tool (`tools/doctor.py` / `pipeline/doctor.py`)."""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.mark.unit
def test_reports_each_missing_component(monkeypatch):
    import pipeline.doctor as doc

    monkeypatch.setattr(doc, "_python_ok", lambda: (False, "Python 3.9 found; 3.11+ required", "Install Python 3.11+"))
    monkeypatch.setattr(doc, "_check_packages", lambda: (False, "Missing: fastapi", "pip install -r requirements.txt"))
    monkeypatch.setattr(doc, "_check_tesseract", lambda: (False, "Tesseract missing", "winget install UB-Mannheim.TesseractOCR"))
    monkeypatch.setattr(doc, "_check_ollama", lambda: (False, "Ollama not running", "ollama serve"))
    monkeypatch.setattr(doc, "_check_translator", lambda: (False, "IndicTrans2 missing", "pip install -r requirements-translation.txt"))
    monkeypatch.setattr(doc, "_check_port", lambda port=8000: (False, f"Port {port} busy", "Set PORT=8001 in .env"))
    monkeypatch.setattr(doc, "_check_writable_dirs", lambda: (False, "Temp not writable", "Check permissions"))
    monkeypatch.setattr(doc, "_check_free_disk", lambda min_gb=2.0: (False, "Free disk < 2 GB", "Free up disk space"))

    results = doc.run_diagnostics()
    names = {r.name for r in results}
    for req in ("python", "packages", "tesseract", "ollama", "translator", "port", "writable", "disk", "path"):
        assert req in names, f"Missing check {req}"
    for r in results:
        if not r.ok:
            assert r.fix, f"Missing fix command for {r.name}"


@pytest.mark.unit
def test_exit_code_on_blocker(monkeypatch):
    import pipeline.doctor as doc

    # Blocker present -> exit 1
    monkeypatch.setattr(
        doc,
        "run_diagnostics",
        lambda port=8000: [
            doc.CheckResult("python", True, "Python 3.11 ok", "", severity="blocker"),
            doc.CheckResult("packages", False, "Missing package", "pip install -r requirements.txt", severity="blocker"),
        ],
    )
    assert doc.main([]) == 1

    # Warnings only (no blockers) -> exit 0
    monkeypatch.setattr(
        doc,
        "run_diagnostics",
        lambda port=8000: [
            doc.CheckResult("python", True, "Python 3.11 ok", "", severity="blocker"),
            doc.CheckResult("ollama", False, "Ollama not installed", "ollama serve", severity="warn"),
        ],
    )
    assert doc.main([]) == 0


@pytest.mark.unit
def test_handles_path_with_spaces_and_brackets(tmp_path, monkeypatch):
    import pipeline.doctor as doc

    tricky = tmp_path / "RentRight (1)" / "app folder [v2]"
    tricky.mkdir(parents=True)
    res = doc.check_path_safety(tricky)
    assert res.ok is True
    assert "spaces" in res.detail.lower() or "supported" in res.detail.lower()

    # Subprocess with list args handles path with spaces & brackets
    out = subprocess.run(
        [sys.executable, "-c", "import sys; print(sys.argv[1])", str(tricky)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert str(tricky) in out.stdout
