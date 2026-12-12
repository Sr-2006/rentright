"""Single command that proves project health across checks and test layers.

Usage:
    python tools/verify_all.py             # run all checks, layers, write docs/VERIFICATION_REPORT.md
    python tools/verify_all.py --dry-run   # list steps and test layers without running pytest
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPORT_PATH = ROOT / "docs" / "VERIFICATION_REPORT.md"

LAYERS = [
    ("unit", "L1 Unit"),
    ("api", "L3 API contract"),
    ("security", "L4 Security"),
    ("privacy", "L5 Privacy"),
    ("resilience", "L6 Resilience & chaos"),
    ("property", "L2 Property"),
    ("e2e", "L8/L9 Browser & a11y"),
    ("eval", "L11 Evaluation"),
]

RUBRIC_ROWS = [
    (1, "A reviewer can tell in 60 seconds why this is not just a chatbot.", "Evidence screen, receipt with 'blocked' count, myth check on the 2-month claim, demo script."),
    (2, "No invented provision can appear, proven by test and by mutation.", "I-1, I-2, I-10, L14 output."),
    (3, "Personal data protected for every provider, with measured recall.", "L5 report, masking recall 100 percent, cache default off."),
    (4, "Works with the model off.", "Degraded mode test and demo step."),
    (5, "Never spins forever, never loses work.", "L6 and L8 resume, cancel, retry tests."),
    (6, "Explains which law applies and why, honestly.", "'Which law protects me?' card, gate matrix test."),
    (7, "Finds what is missing, not only what is wrong.", "Gap detector golden test and demo."),
    (8, "Shows money and dates, not just clauses.", "Money and ICS tests, calendar import check."),
    (9, "Helps the tenant act.", "Negotiation kit, print report, help screen."),
    (10, "Six languages, labelled honestly.", "L10, banner, NATIVE_REVIEW.md."),
    (11, "Accessible on a cheap phone.", "L9, 44 px targets, 60 KB JS, offline shell."),
    (12, "Numbers, not adjectives, in the evaluation.", "summary.json, gold set of 40 or more, baseline table (user-filled)."),
    (13, "Runs on the user's machine first try.", "doctor, run.ps1, windows CI, fresh-extract test."),
    (14, "Every limit stated plainly.", "Receipt 'not checked' list, README limits, FINAL_REPORT."),
]


def _run_step(cmd: list[str]) -> tuple[int, str]:
    proc = subprocess.run(cmd, check=False, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return proc.returncode, (proc.stdout + "\n" + proc.stderr).strip()


def _parse_pytest_counts(output: str) -> tuple[int, int, int, str]:
    passed = failed = skipped = 0
    for m in re.finditer(r"(\d+)\s+(passed|failed|error|errors|skipped|xfailed)", output):
        n, kind = int(m.group(1)), m.group(2)
        if kind == "passed":
            passed += n
        elif kind in ("failed", "error", "errors"):
            failed += n
        elif kind == "skipped":
            skipped += n
    reason = ""
    if "no tests collected" in output.lower():
        reason = "no tests tagged with marker yet"
    elif skipped:
        reason = "missing optional dependency/pack or RR_LIVE!=1"
    return passed, failed, skipped, reason


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify RentRight checks and test layers.")
    parser.add_argument("--dry-run", action="store_true", help="Print plan and layers without running full suite.")
    args = parser.parse_args()

    checks: list[tuple[str, list[str]]] = [
        ("check_py311", [sys.executable, str(ROOT / "tools" / "check_py311.py")]),
    ]
    lint_script = ROOT / "tools" / "lawset_lint.py"
    if lint_script.exists():
        checks.append(("lawset_lint", [sys.executable, str(lint_script)]))
    checks.append(("build_ui_strings", [sys.executable, str(ROOT / "tools" / "build_ui_strings.py")]))

    if args.dry_run:
        print("Checks:", ", ".join(name for name, _ in checks))
        print("Layers:", ", ".join(marker for marker, _ in LAYERS))
        return 0

    any_failure = False
    check_results: list[tuple[str, str, str]] = []
    for name, cmd in checks:
        rc, out = _run_step(cmd)
        status = "PASS" if rc == 0 else "FAIL"
        if rc != 0:
            any_failure = True
        check_results.append((name, status, out.splitlines()[-1] if out else ""))
        print(f"[{status}] {name}")

    layer_rows: list[tuple[str, str, int, int, int, int, str]] = []
    for marker, label in LAYERS:
        rc, out = _run_step([sys.executable, "-m", "pytest", "-q", "-m", marker])
        passed, failed, skipped, reason = _parse_pytest_counts(out)
        # pytest exit code 5 means "no tests collected" for that marker
        if rc not in (0, 5):
            any_failure = True
        total = passed + failed + skipped
        status = "PASS" if rc in (0, 5) else "FAIL"
        layer_rows.append((label, marker, total, passed, failed, skipped, reason or status))
        print(f"[{status}] {label} ({marker}): {passed} passed, {failed} failed, {skipped} skipped")

    # Full suite pass
    rc_all, out_all = _run_step([sys.executable, "-m", "pytest", "-q"])
    all_passed, all_failed, all_skipped, _ = _parse_pytest_counts(out_all)
    if rc_all != 0:
        any_failure = True
    print(f"[{'PASS' if rc_all == 0 else 'FAIL'}] Full pytest: {all_passed} passed, {all_failed} failed, {all_skipped} skipped")

    # Check eval summary if present
    eval_summary_path = ROOT / "eval" / "results" / "summary.json"
    eval_note = "NOT VERIFIED HERE (eval/results/summary.json not yet generated)"
    if eval_summary_path.exists():
        try:
            es = json.loads(eval_summary_path.read_text(encoding="utf-8"))
            eval_note = f"mode={es.get('mode', '?')}, gates_passed={es.get('gates_passed', '?')}"
        except (OSError, json.JSONDecodeError):
            eval_note = "present (unreadable)"

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Verification Report",
        "",
        "Generated by `python tools/verify_all.py`.",
        "",
        "## Static & Integrity Checks",
        "",
        "| Check | Status | Note |",
        "| --- | --- | --- |",
    ]
    for name, st, note in check_results:
        lines.append(f"| `{name}` | {st} | {note} |")
    lines += [
        "",
        "## Test Layers",
        "",
        "| Layer | Marker | Run | Passed | Failed | Skipped | Note |",
        "| --- | --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for label, marker, total, p, f, s, reason in layer_rows:
        lines.append(f"| {label} | `{marker}` | {total} | {p} | {f} | {s} | {reason} |")
    lines.append(f"| **Full suite** | `all` | {all_passed + all_failed + all_skipped} | {all_passed} | {all_failed} | {all_skipped} | {'PASS' if rc_all == 0 else 'FAIL'} |")
    lines += [
        "",
        "## Live / Machine-Dependent Checks",
        "",
        f"- Real Ollama (`RR_LIVE=1`): {'enabled' if os.getenv('RR_LIVE') == '1' else 'NOT VERIFIED HERE (`RR_LIVE=1 python -m pytest -m live`)'}",
        f"- Eval summary: {eval_note}",
        "",
        "## Part 9 Rubric",
        "",
        "| # | Criterion | Evidence required | Status |",
        "| ---: | --- | --- | --- |",
    ]
    for num, crit, ev in RUBRIC_ROWS:
        lines.append(f"| {num} | {crit} | {ev} | Pending WP completion |")

    REPORT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 1 if any_failure else 0


if __name__ == "__main__":
    sys.exit(main())
