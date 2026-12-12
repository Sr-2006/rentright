"""Societal report: what tenants are signing, across every collected agreement (anonymous totals only).

python -m eval.aggregate [--include-synthetic] [--provider ...]
"""
import argparse
import csv
import statistics
from collections import defaultdict
from pathlib import Path

from pipeline.llm import get_client
from pipeline.run import Answers, analyse

from .common import RESULTS, agreements, read_text

BASELINE_DIR = Path(__file__).parent / "baseline_web"
VALID_VERDICTS = ("correct", "incorrect", "misgrounded", "wrong_law", "invented")


def aggregate_baseline_reviews(csv_path: Path | None = None) -> dict:
    """Summarize human-scored chatbot verdicts from `eval/baseline_web/*.csv`."""
    files = [csv_path] if csv_path is not None else sorted(BASELINE_DIR.glob("*.csv"))
    by_sys: dict[str, dict[str, int]] = defaultdict(lambda: {v: 0 for v in VALID_VERDICTS} | {"total": 0})
    versions: dict[str, set[str]] = defaultdict(set)
    filled_rows = 0

    for fp in files:
        if not fp or not fp.exists():
            continue
        with fp.open(encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                sys_name = (row.get("system") or "").strip().lower()
                verdict = (row.get("verdict") or "").strip().lower()
                citation = (row.get("citation") or "").strip()
                ans = (row.get("baseline_answer") or "").strip()
                mv = (row.get("model_version") or "").strip()
                if not sys_name or (not verdict and not citation and not ans):
                    continue
                filled_rows += 1
                by_sys[sys_name]["total"] += 1
                if verdict in VALID_VERDICTS:
                    by_sys[sys_name][verdict] += 1
                if mv:
                    versions[sys_name].add(mv)

    summary_sys: dict[str, dict] = {}
    for sys_name, counts in sorted(by_sys.items()):
        tot = counts["total"] or 1
        row = dict(counts)
        row["correct_rate"] = round(counts["correct"] / tot, 3)
        bad = counts["incorrect"] + counts["misgrounded"] + counts["wrong_law"] + counts["invented"]
        row["problem_rate"] = round(bad / tot, 3)
        row["model_versions"] = sorted(versions.get(sys_name, set()))
        summary_sys[sys_name] = row

    return {
        "filled_rows": filled_rows,
        "user_recorded": filled_rows > 0,
        "by_system": summary_sys,
    }

CHECKS = [
    ("Deposit above 2 months' rent", lambda r, ids: (r.key_facts.deposit_months or 0) > 2),
    ("Deposit forfeited on early exit", lambda r, ids: "CA-74" in ids),
    ("Landlord gives shorter or no notice", lambda r, ids: "TPA-106" in ids),
    ("Landlord may enter without notice", lambda r, ids: bool({"MTA-17", "KRA-48-3"} & ids)),
    ("Possession taken without notice", lambda r, ids: "TPA-111-114A" in ids or "KRA-27" in ids),
    ("Utilities can be cut", lambda r, ids: bool({"MTA-20", "KRA-49"} & ids)),
    ("Major repairs put on the tenant", lambda r, ids: bool({"MTA-15-2-6", "KRA-47"} & ids)),
    ("Landlord not liable for any loss", lambda r, ids: "REF-LIABILITY-WAIVER" in ids),
    ("Arbitrator chosen by the landlord", lambda r, ids: "REF-DISPUTE-FORUM" in ids),
    ("Landlord can change terms alone", lambda r, ids: "REF-UNILATERAL-CHANGE" in ids),
    ("Lease over 12 months, unregistered", lambda r, ids: "TPA-107" in ids),
]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--include-synthetic", action="store_true")
    ap.add_argument("--provider")
    args = ap.parse_args(argv)
    llm = get_client(args.provider)
    reports = []
    for _, doc, labels in agreements(None, args.include_synthetic):
        gi = labels.get("gate_input", {})
        reports.append(analyse(read_text(doc), Answers(area=gi.get("area", "bengaluru"),
                                                       monthly_rent=gi.get("monthly_rent"),
                                                       completion_year=gi.get("completion_year")), llm))
    n = len(reports)
    if not n:
        print("No agreements in eval/data.")
        return 1
    lines = [f"# What tenants are signing ({n} agreements)", "", "| Finding | Agreements | Share |", "| --- | --- | --- |"]
    for name, test in CHECKS:
        k = sum(1 for r in reports if test(r, {x.id for c in r.clauses for f in c.flags for x in f.citations}))
        lines.append(f"| {name} | {k} | {k / n:.0%} |")
    months = [r.key_facts.deposit_months for r in reports if r.key_facts.deposit_months]
    vague = [r.summary.notes for r in reports]
    lines += ["", f"- Median deposit: {statistics.median(months):g} months of rent" if months else "- Median deposit: not available",
              f"- Vague phrases per agreement: {statistics.mean(vague):.1f} on average",
              f"- Karnataka Rent Act applies to {sum(r.gate.status == 'applies' for r in reports)} of {n}"]
    base = aggregate_baseline_reviews()
    if base["filled_rows"]:
        lines += ["", "## Human-recorded chatbot comparison", "",
                  "| System | Total | Correct | Incorrect | Misgrounded | Wrong law | Invented |",
                  "| --- | --- | --- | --- | --- | --- | --- |"]
        for sys_name, srow in base["by_system"].items():
            lines.append(
                f"| {sys_name} | {srow['total']} | {srow['correct']} | {srow['incorrect']} "
                f"| {srow['misgrounded']} | {srow['wrong_law']} | {srow['invented']} |"
            )
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "societal_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
