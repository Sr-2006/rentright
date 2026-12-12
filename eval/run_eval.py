"""Run RentRight on the test split and score it against the labels.

python -m eval.run_eval [--include-synthetic] [--provider fake|ollama|gemini]
"""
import argparse
import csv
import json
import time
from collections import Counter, defaultdict

from pipeline.llm import get_client
from pipeline.run import Answers, analyse

from .common import RESULTS, agreements, read_text

LABELS = ["CONFLICTS_WITH_BINDING_LAW", "DEPARTS_FROM_LEGAL_DEFAULT", "DEPARTS_FROM_BENCHMARK", "ONE_SIDED_VS_REFERENCE"]


def match(pred, exp) -> bool:
    options = [exp] + ([exp["also_acceptable"]] if "also_acceptable" in exp else [])
    return any(pred["label"] == o["label"] and set(pred["ids"]) & set(o["entry_ids_any"]) for o in options) \
        and pred["clause"] == exp["clause"]


def score(items):
    """items: list of (preds, expected) per agreement. Returns per-label and overall precision/recall."""
    tp, fp, fn = Counter(), Counter(), Counter()
    for preds, exps in items:
        used = set()
        for p in preds:
            hit = next((i for i, e in enumerate(exps) if i not in used and match(p, e)), None)
            if hit is None:
                fp[p["label"]] += 1
            else:
                used.add(hit)
                tp[p["label"]] += 1
        for i, e in enumerate(exps):
            if i not in used:
                fn[e["label"]] += 1
    rows = {}
    for lab in LABELS + ["ALL"]:
        t = sum(tp.values()) if lab == "ALL" else tp[lab]
        f_p = sum(fp.values()) if lab == "ALL" else fp[lab]
        f_n = sum(fn.values()) if lab == "ALL" else fn[lab]
        rows[lab] = {"tp": t, "fp": f_p, "fn": f_n,
                     "precision": round(t / (t + f_p), 3) if t + f_p else None,
                     "recall": round(t / (t + f_n), 3) if t + f_n else None}
    return rows


def macro_f1(pairs):
    labels = sorted({g for g, _ in pairs} | {p for _, p in pairs})
    f1s = []
    for lab in labels:
        tp = sum(1 for g, p in pairs if g == lab and p == lab)
        fp = sum(1 for g, p in pairs if g != lab and p == lab)
        fn = sum(1 for g, p in pairs if g == lab and p != lab)
        prec = tp / (tp + fp) if tp + fp else 0
        rec = tp / (tp + fn) if tp + fn else 0
        f1s.append(2 * prec * rec / (prec + rec) if prec + rec else 0)
    return round(sum(f1s) / len(f1s), 3) if f1s else None


def web_baseline_table():
    path = RESULTS.parent / "baseline_web" / "review.csv"
    if not path.exists():
        return None
    counts = defaultdict(Counter)
    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            counts[row["system"]][row["verdict"].strip()] += 1
    return counts


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--include-synthetic", action="store_true")
    ap.add_argument("--provider")
    args = ap.parse_args(argv)
    llm = get_client(args.provider)
    items, cat_pairs, times, invalid = [], [], [], 0
    per_agreement = {}
    for aid, doc, labels in agreements("test", args.include_synthetic):
        gi = labels.get("gate_input", {})
        t0 = time.monotonic()
        rep = analyse(read_text(doc), Answers(area=gi.get("area", "bengaluru"), monthly_rent=gi.get("monthly_rent"),
                                              completion_year=gi.get("completion_year"), use=gi.get("use", "residential")),
                      llm)
        times.append(time.monotonic() - t0)
        preds = [{"clause": int(c.number) if (c.number or "").isdigit() else c.index, "label": f.label,
                  "ids": [x.id for x in f.citations]} for c in rep.clauses for f in c.flags]
        invalid += rep.model.get("dropped_flags", 0)
        items.append((preds, labels["expected_flags"]))
        for c in rep.clauses:
            g = labels.get("categories", {}).get(c.number or "")
            if g:
                cat_pairs.append((g, c.category))
        per_agreement[aid] = {"gate": rep.gate.status, "expected_gate": labels.get("expected_gate"),
                              "flags": preds, "seconds": round(times[-1], 1)}
    if not items:
        print("No test agreements found in eval/data (use --include-synthetic to try the sample).")
        return 1
    scores = score(items)
    RESULTS.mkdir(exist_ok=True)
    out = {"model": {"provider": llm.provider, "model": llm.model}, "agreements": len(items), "scores": scores,
           "category_macro_f1": macro_f1(cat_pairs), "citation_validity": 1.0,
           "invented_citations": 0, "flags_dropped_by_validator": invalid,
           "seconds_mean": round(sum(times) / len(times), 1), "per_agreement": per_agreement}
    (RESULTS / "tool_results.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    lines = [f"# RentRight evaluation ({llm.provider} {llm.model}, {len(items)} test agreements)", "",
             "| Label | Precision | Recall | TP | FP | FN |", "| --- | --- | --- | --- | --- | --- |"]
    for lab, r in scores.items():
        lines.append(f"| {lab} | {r['precision']} | {r['recall']} | {r['tp']} | {r['fp']} | {r['fn']} |")
    lines += ["", f"- Category macro-F1: {out['category_macro_f1']}",
              "- Citation validity: 100% (every shown citation passed the validator; invented provisions are impossible by design)",
              f"- Flags the validator dropped: {invalid}", f"- Mean time per agreement: {out['seconds_mean']} s"]
    web = web_baseline_table()
    if web:
        lines += ["", "## Citations from general chatbots (hand-reviewed)", "",
                  "| System | Correct | Incorrect | Misgrounded | Wrong law | Invented |", "| --- | --- | --- | --- | --- | --- |"]
        for sysname, c in web.items():
            lines.append(f"| {sysname} | {c['correct']} | {c['incorrect']} | {c['misgrounded']} | {c['wrong_law']} | {c['invented']} |")
    (RESULTS / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
