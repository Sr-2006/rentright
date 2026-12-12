"""Societal report: what tenants are signing, across every collected agreement (anonymous totals only).

python -m eval.aggregate [--include-synthetic] [--provider ...]
"""
import argparse
import statistics

from pipeline.llm import get_client
from pipeline.run import Answers, analyse

from .common import RESULTS, agreements, read_text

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
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "societal_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
