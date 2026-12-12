"""Law-set lint, coverage, and version stamp tests."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from pipeline.lawset import compute_lawset_version, lawset_coverage

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.unit
def test_clean_repo_passes():
    res = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "lawset_lint.py")],
        check=False,
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert res.returncode == 0, res.stdout + res.stderr
    assert "44" in res.stdout


@pytest.mark.unit
def test_duplicate_id_detected(tmp_path):
    from tools.lawset_lint import lint_repo

    data_dir = tmp_path / "data"
    shutil.copytree(ROOT / "data", data_dir)
    law_path = data_dir / "legal_reference_set.json"
    raw = json.loads(law_path.read_text(encoding="utf-8"))
    raw["entries"].append(dict(raw["entries"][0]))
    law_path.write_text(json.dumps(raw), encoding="utf-8")

    errors, _ = lint_repo(ROOT, data_dir=data_dir)
    assert any("duplicate" in e.lower() for e in errors), errors


@pytest.mark.unit
def test_unknown_reference_in_code_detected(tmp_path):
    from tools.lawset_lint import lint_repo

    fake_root = tmp_path / "repo"
    shutil.copytree(ROOT / "data", fake_root / "data")
    shutil.copytree(ROOT / "pipeline", fake_root / "pipeline")
    shutil.copytree(ROOT / "i18n", fake_root / "i18n")

    explain_path = fake_root / "pipeline" / "explain.py"
    txt = explain_path.read_text(encoding="utf-8")
    txt = txt.replace('"MTA-11-1":', '"FAKE-999":', 1)
    explain_path.write_text(txt, encoding="utf-8")

    errors, _ = lint_repo(fake_root, data_dir=fake_root / "data")
    assert any("FAKE-999" in e for e in errors), errors


@pytest.mark.unit
def test_lawset_version_changes_when_data_changes(tmp_path):
    data_dir = tmp_path / "data"
    shutil.copytree(ROOT / "data", data_dir)
    v1 = compute_lawset_version(data_dir)
    assert "as amended to Karnataka Act 07 of 2026" in v1

    law_path = data_dir / "legal_reference_set.json"
    raw = json.loads(law_path.read_text(encoding="utf-8"))
    raw["entries"][0]["notes"] = (raw["entries"][0].get("notes") or "") + " modified"
    law_path.write_text(json.dumps(raw), encoding="utf-8")
    v2 = compute_lawset_version(data_dir)
    assert v1 != v2


@pytest.mark.unit
def test_coverage_counts_dynamic():
    cov = lawset_coverage()
    assert cov["total"] == 44
    assert cov["central_and_model"] == 21
    assert cov["karnataka_rent_act"] == 23
    assert cov["review_required"] == 11
