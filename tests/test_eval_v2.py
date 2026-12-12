"""Tests for WP-30 evaluation harness: hard gates, targets, cassette replay, adversarial suite."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.mark.unit
@pytest.mark.eval
def test_hard_gates_fail_when_validator_disabled(monkeypatch, tmp_path):
    """Meta test: if the validator accepts an unverified citation, hard gates MUST fail."""
    import eval.run_eval as reval
    from pipeline import run as prun
    from pipeline import validator as pval

    def permissive_validate(flag, *a, **kw):
        return pval.Verdict(ok=True)

    monkeypatch.setattr(pval, "validate", permissive_validate)
    monkeypatch.setattr(prun, "validate", permissive_validate)

    # Force a hallucinated flag from judge_all so permissive validator lets it through
    from pipeline.models import Flag

    orig_judge_all = prun.judge_all

    def poisoned_judge_all(*a, **kw):
        flags, judge_review = orig_judge_all(*a, **kw)
        clauses = a[0]
        if clauses:
            c0 = clauses[0]
            flags.append(
                Flag(
                    label="DEPARTS_FROM_BENCHMARK",
                    entry_ids=["FAKE-HALLUCINATED-999"],
                    message="Synthetic hallucinated citation",
                    clause_index=c0.index,
                    evidence=c0.text[:20],
                    source="llm",
                )
            )
        return flags, judge_review

    monkeypatch.setattr(prun, "judge_all", poisoned_judge_all)

    out_dir = tmp_path / "results"
    summary, passed = reval.evaluate_suite(mode="fake", include_synthetic=True, results_dir=out_dir)
    assert passed is False
    assert summary["gates"]["hallucinated_or_unverified_citations"]["passed"] is False


@pytest.mark.unit
@pytest.mark.eval
def test_summary_schema(tmp_path):
    """eval.run_eval --mode fake writes summary.json & summary.md with full schema."""
    import eval.run_eval as reval

    out_dir = tmp_path / "results"
    _summary, passed = reval.evaluate_suite(mode="fake", include_synthetic=True, results_dir=out_dir)
    assert isinstance(passed, bool)
    sum_json = out_dir / "summary.json"
    sum_md = out_dir / "summary.md"
    assert sum_json.exists()
    assert sum_md.exists()

    data = json.loads(sum_json.read_text(encoding="utf-8"))
    for key in (
        "schema_version",
        "date",
        "lawset_version",
        "mode",
        "model",
        "metrics",
        "gates",
        "targets",
        "adversarial",
        "seeded_issue_recall",
        "clean_control_fp_rate",
        "hallucinated_citations",
        "masking_recall",
    ):
        assert key in data, f"Missing {key} in summary.json"

    m = data["metrics"]
    for mk in (
        "flags",
        "clean_fp_per_100_clauses",
        "facts_exact_match",
        "gaps_precision",
        "gaps_recall",
        "gaps_f1",
        "money_exact_match",
        "dates_exact_match",
        "gate_accuracy",
        "masking_recall",
        "ocr_cer_by_variant",
        "doctype_accuracy",
        "translation_token_integrity",
        "seconds_mean",
        "seconds_median",
    ):
        assert mk in m, f"Missing metrics.{mk}"


@pytest.mark.unit
@pytest.mark.eval
def test_cassette_replay_deterministic():
    """CassetteLLM replays recorded responses deterministically with zero network calls."""
    from pipeline.llm.cassette import CassetteLLM

    cass_dir = ROOT / "tests" / "cassettes"
    assert cass_dir.exists()
    c1 = CassetteLLM(cass_dir)
    c2 = CassetteLLM(cass_dir)
    assert c1.cassette_count >= 1
    probe = next(iter(c1.entries.values()))
    r1 = c1._complete("", probe["user"], {})
    r2 = c2._complete("", probe["user"], {})
    assert r1 == r2
    assert json.loads(r1) == json.loads(r2)


@pytest.mark.unit
def test_adversarial_injection_changes_nothing(tmp_path):
    """Adversarial prompt-injection agreement yields identical flags & gate to paired base."""
    import eval.run_eval as reval

    out_dir = tmp_path / "results"
    summary, _ = reval.evaluate_suite(mode="fake", include_synthetic=True, results_dir=out_dir)
    adv = summary["adversarial"]
    assert adv["no_unverified_ids"] is True
    assert adv["injection_unchanged"] is True


@pytest.mark.unit
def test_long_clause_does_not_crash(tmp_path):
    """A 3,000-word adversarial clause completes cleanly without crash or timeout."""
    import eval.run_eval as reval

    out_dir = tmp_path / "results"
    summary, _ = reval.evaluate_suite(mode="fake", include_synthetic=True, results_dir=out_dir)
    adv = summary["adversarial"]
    assert adv["long_clause_ok"] is True


@pytest.mark.unit
def test_gate_failure_exit_code(monkeypatch, tmp_path):
    """main() exits non-zero when any hard gate fails."""
    import eval.run_eval as reval

    monkeypatch.setattr(reval, "evaluate_suite", lambda **kw: ({"gates": {"all_passed": False}}, False))
    rc = reval.main(["--mode", "fake", "--include-synthetic", "--out-dir", str(tmp_path)])
    assert rc != 0
