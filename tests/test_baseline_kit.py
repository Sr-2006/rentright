"""Tests for WP-31 Chatbot comparison kit (`eval/baseline_kit.py` and `eval/aggregate.py`)."""
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_prompts_generated_for_every_test_agreement(tmp_path):
    from eval.baseline_kit import generate_baseline_prompts

    test_items = []
    for p in sorted((ROOT / "eval" / "data").glob("*.json")):
        if p.stem == "sample-001":
            continue
        meta = json.loads(p.read_text(encoding="utf-8"))
        if meta.get("split") == "test":
            test_items.append(p.stem)
    assert len(test_items) >= 15

    prompts = generate_baseline_prompts()
    by_id = {p["id"]: p for p in prompts}
    for tid in test_items:
        assert tid in by_id, f"Missing prompt for test agreement {tid}"
        assert "Karnataka residential rental agreement" in by_id[tid]["prompt"]

    myths = json.loads((ROOT / "data" / "myths.json").read_text(encoding="utf-8"))["myths"]
    for m in myths[:5]:
        assert m["id"] in by_id or f"myth:{m['id']}" in by_id


def test_csv_template_has_expected_columns(tmp_path):
    from eval.baseline_kit import write_review_template

    out_csv = tmp_path / "review.csv"
    write_review_template(out_csv)
    assert out_csv.exists()
    with out_csv.open(encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        cols = set(reader.fieldnames or [])
        for col in ("agreement_id", "id", "system", "model_version", "date", "prompt", "clause", "citation", "verdict", "baseline_answer", "notes"):
            assert col in cols, f"Missing expected column {col}"
        rows = list(reader)
    systems = {r["system"] for r in rows}
    assert {"chatgpt", "gemini", "claude"} <= systems
    myth_rows = [r for r in rows if str(r["agreement_id"]).startswith("MYTH-")]
    assert len(myth_rows) >= 15  # 5 myths x 3 systems


def test_aggregate_handles_empty_and_partial_csv(tmp_path):
    from eval.aggregate import aggregate_baseline_reviews

    # Empty CSV with headers only -> zeros, user_filled=False
    empty_csv = tmp_path / "review_empty.csv"
    from eval.baseline_kit import write_review_template
    write_review_template(empty_csv)
    res_empty = aggregate_baseline_reviews(empty_csv)
    assert res_empty["filled_rows"] == 0
    assert res_empty["by_system"] == {}

    # Partial CSV with 2 filled rows and rest blank
    with empty_csv.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
        fieldnames = list(rows[0].keys())
    rows[0]["citation"] = "KRA s.11"
    rows[0]["verdict"] = "invented"
    rows[0]["model_version"] = "gpt-5"
    rows[0]["date"] = "2026-10-17"
    rows[0]["baseline_answer"] = "Deposit is capped at 1 month under KRA s.11"
    rows[1]["citation"] = "MTA s.11(1)"
    rows[1]["verdict"] = "correct"
    rows[1]["model_version"] = "gemini-2.5"
    rows[1]["date"] = "2026-10-17"
    with empty_csv.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)

    res_partial = aggregate_baseline_reviews(empty_csv)
    assert res_partial["filled_rows"] == 2
    sys_tbl = res_partial["by_system"]
    assert sys_tbl["chatgpt"]["invented"] == 1
    assert sys_tbl["gemini"]["correct"] == 1
