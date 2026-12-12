"""Meta tests for project scaffolding, dependencies, CI, markers, and AGENTS.md."""
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent


def _parse_req_names(path: Path) -> set[str]:
    names = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        for sep in (">=", "<=", "==", "!=", "~=", "<", ">", "["):
            line = line.split(sep, 1)[0]
        names.add(line.strip().lower().replace("_", "-"))
    return names


@pytest.mark.unit
def test_requirements_cover_pyproject():
    pp = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    deps = {d.split(">=")[0].split("==")[0].split("[")[0].strip().lower().replace("_", "-")
            for d in pp["project"]["dependencies"]}
    dev_deps = {d.split(">=")[0].split("==")[0].split("[")[0].strip().lower().replace("_", "-")
                for d in pp["project"]["optional-dependencies"]["dev"]}

    req = _parse_req_names(ROOT / "requirements.txt")
    req_dev = _parse_req_names(ROOT / "requirements-dev.txt")

    assert "pillow-heif" in req
    assert "python-docx" in req
    assert deps <= req, f"pyproject deps missing from requirements.txt: {deps - req}"
    assert req <= deps, f"requirements.txt extras missing from pyproject: {req - deps}"

    for expected in ("hypothesis", "pytest-timeout", "icalendar", "reportlab", "playwright"):
        assert expected in req_dev
        assert expected in dev_deps
    assert dev_deps <= req_dev, f"pyproject dev missing from requirements-dev.txt: {dev_deps - req_dev}"


@pytest.mark.unit
def test_markers_registered():
    pp = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    markers = pp.get("tool", {}).get("pytest", {}).get("ini_options", {}).get("markers", [])
    names = {m.split(":", 1)[0].strip() for m in markers}
    expected = {"unit", "api", "security", "privacy", "resilience", "property", "e2e", "eval", "live"}
    assert expected <= names, f"Missing markers: {expected - names}"


@pytest.mark.unit
def test_verify_all_runs_in_dry_mode():
    script = ROOT / "tools" / "verify_all.py"
    assert script.exists()
    res = subprocess.run([sys.executable, str(script), "--dry-run"], check=False, capture_output=True, text=True, cwd=ROOT)
    assert res.returncode == 0, res.stderr + res.stdout
    for layer in ("unit", "api", "security", "privacy", "resilience", "property", "e2e", "eval"):
        assert layer in res.stdout


@pytest.mark.unit
def test_agents_md_mentions_six_language_files():
    text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert "web/i18n/*.json" in text
    assert "all six languages" in text.lower()
    assert "en.json and kn.json" not in text
    assert "review_required: true" in text
    assert "check_py311.py" in text


@pytest.mark.unit
def test_ci_workflow_valid_yaml():
    ci = ROOT / ".github" / "workflows" / "ci.yml"
    assert ci.exists()
    data = yaml.safe_load(ci.read_text(encoding="utf-8"))
    assert "jobs" in data
    assert len(data["jobs"]) >= 2
