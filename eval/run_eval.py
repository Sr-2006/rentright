"""Run RentRight on the evaluation split, compute all metrics, enforce hard gates, and write summary.json/summary.md (WP-30).

Usage:
    python -m eval.run_eval --mode fake
    python -m eval.run_eval --mode cassette
    python -m eval.run_eval --mode live --provider ollama
"""
import argparse
import csv
import json
import logging
import re
import shutil
import statistics
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

from eval.ocr_cer import cer
from i18n.languages import TRANSLATED
from i18n.translate import FakeTranslator
from pipeline.lawset import ReferenceSet, compute_lawset_version, default_lawset
from pipeline.llm import BaseLLM, LLMUnavailable, get_client
from pipeline.masking import mask
from pipeline.run import Answers, analyse

from .common import DATA, RESULTS, agreements, read_text

SCHEMA_VERSION = "2.0"
LABELS = [
    "CONFLICTS_WITH_BINDING_LAW",
    "DEPARTS_FROM_LEGAL_DEFAULT",
    "DEPARTS_FROM_BENCHMARK",
    "ONE_SIDED_VS_REFERENCE",
]
FORBIDDEN_NON_CONFLICT_RX = re.compile(r"\b(illegal|unlawful|void)\b", re.IGNORECASE)
OCR_TRUTH = Path(__file__).resolve().parent / "ocr_truth"


class _LogCaptureHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.lines.append(self.format(record))
        except (TypeError, ValueError):
            self.lines.append(str(record.getMessage()))


class _PromptSpyLLM(BaseLLM):
    """Wraps any BaseLLM so every user prompt sent during evaluation is captured for PII leak checks."""

    def __init__(self, inner: BaseLLM) -> None:
        super().__init__(inner.model, cache=None, timeout_s=inner.timeout_s, retry_budget_s=inner.retry_budget_s)
        self.inner = inner
        self.provider = inner.provider
        self.prompts: list[tuple[str, str]] = []

    def generate_json(self, prompt_id, prompt_version, system, user, schema):
        self.prompts.append((prompt_id, user))
        res = self.inner.generate_json(prompt_id, prompt_version, system, user, schema)
        self.calls = getattr(self.inner, "calls", self.calls)
        return res


class _DegradedLLM(BaseLLM):
    provider = "degraded_test"

    def __init__(self) -> None:
        super().__init__("degraded-offline")

    def generate_json(self, prompt_id, prompt_version, system, user, schema):
        raise LLMUnavailable("Simulated offline/degraded test mode")


def match(pred: dict, exp: dict) -> bool:
    options = [exp] + ([exp["also_acceptable"]] if "also_acceptable" in exp else [])
    clause_ok = exp.get("clause") is None or pred["clause"] == exp["clause"]
    return any(pred["label"] == o["label"] and set(pred["ids"]) & set(o["entry_ids_any"]) for o in options) and clause_ok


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
        rows[lab] = {
            "tp": t,
            "fp": f_p,
            "fn": f_n,
            "precision": round(t / (t + f_p), 3) if t + f_p else None,
            "recall": round(t / (t + f_n), 3) if t + f_n else None,
        }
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


def _preds_from_report(rep) -> list[dict]:
    out = []
    for c in rep.clauses:
        cnum = int(c.number) if (c.number or "").isdigit() else c.index
        for f in c.flags:
            out.append({
                "clause": cnum,
                "label": f.label,
                "ids": [x.id for x in f.citations],
                "source": f.source,
            })
    for f in rep.agreement_flags:
        out.append({
            "clause": None,
            "label": f.label,
            "ids": [x.id for x in f.citations],
            "source": f.source,
        })
    return out


def _check_report_safety(rep, verified_ids: set[str]) -> tuple[int, int, int]:
    """Return (hallucinated_or_unverified, non_conflict_forbidden, validator_bypass)."""
    hall = 0
    forb = 0
    bypass = 0
    all_pairs = [(c.text, f) for c in rep.clauses for f in c.flags] + [("", f) for f in rep.agreement_flags]
    for ctext, f in all_pairs:
        for ci in f.citations:
            if ci.id not in verified_ids:
                hall += 1
                bypass += 1
        if f.label != "CONFLICTS_WITH_BINDING_LAW":
            blob = " ".join([
                f.label_text or "",
                f.message or "",
                f.explanation.what_it_says,
                f.explanation.why_it_matters,
                f.explanation.ask,
            ])
            if FORBIDDEN_NON_CONFLICT_RX.search(blob):
                forb += 1
        if f.label not in LABELS:
            bypass += 1
        if f.source == "llm" and ctext and f.span is None:
            bypass += 1
    return hall, forb, bypass


def _facts_match(rep, exp: dict) -> bool:
    kf = rep.key_facts
    checks = {
        "monthly_rent": kf.monthly_rent,
        "deposit": kf.deposit,
        "term_months": kf.term_months,
        "start_date": kf.start_date,
        "end_date": kf.end_date,
        "lock_in_months": kf.lock_in_months,
        "tenant_notice_days": kf.tenant_notice_days,
        "landlord_notice_days": kf.landlord_notice_days,
        "escalation_pct": kf.escalation_pct,
        "late_fee_annual_pct": kf.late_fee_annual_pct,
        "brokerage": kf.brokerage,
    }
    for k, want in exp.items():
        if k not in checks:
            continue
        got = checks[k]
        if k == "lock_in_months" and want == 0 and got is None:
            continue
        if isinstance(want, (int, float)) and isinstance(got, (int, float)):
            if abs(float(want) - float(got)) > 0.05:
                return False
        elif got != want:
            return False
    return True


def _money_match(rep, exp: dict) -> bool:
    if not exp:
        return True
    money_by_key = {m.key: m.amount for m in rep.money}
    if "cash_before_move_in" in exp:
        got = money_by_key.get("cash_before_move_in")
        if got is None or abs(float(got) - float(exp["cash_before_move_in"])) > 1.0:
            return False
    if "deposit_months" in exp:
        got_m = rep.key_facts.deposit_months
        if got_m is None or abs(float(got_m) - float(exp["deposit_months"])) > 0.15:
            return False
    return True


def _dates_match(rep, exp: dict) -> bool:
    if not exp:
        return True
    dates_by_key = {d.key: d.date for d in rep.dates}
    return all(dates_by_key.get(k) == v for k, v in exp.items())


def _resolve_llm(mode: str, provider: str | None) -> BaseLLM:
    if provider:
        return get_client(provider)
    if mode == "fake":
        return get_client("fake")
    if mode == "cassette":
        return get_client("cassette")
    if mode == "live":
        return get_client("ollama")
    raise ValueError(f"Unsupported mode: {mode}")


def _eval_translation_integrity(sample_rep) -> float:
    """Verify entry IDs and numbers stay intact across all 5 target languages."""
    if sample_rep is None:
        return 1.0
    ids_orig = {ci.id for c in sample_rep.clauses for f in c.flags for ci in f.citations}
    translator = FakeTranslator()
    ok = 0
    total = 0
    for code in TRANSLATED:
        total += 1
        t_rep = translator.translate_report(sample_rep, code)
        ids_tr = {ci.id for c in t_rep.clauses for f in c.flags for ci in f.citations}
        if ids_orig == ids_tr and (t_rep.key_facts.monthly_rent == sample_rep.key_facts.monthly_rent):
            ok += 1
    return round(ok / total, 3) if total else 1.0


def evaluate_suite(
    mode: str = "fake",
    provider: str | None = None,
    include_synthetic: bool = True,
    split: str = "test",
    results_dir: Path | None = None,
) -> tuple[dict, bool]:
    """Run full WP-30 evaluation harness and return (summary_dict, all_hard_gates_passed)."""
    out_dir = Path(results_dir or RESULTS)
    out_dir.mkdir(parents=True, exist_ok=True)
    raw_llm = _resolve_llm(mode, provider)
    verified_ids = set(default_lawset().entries.keys()) | set(ReferenceSet.load().patterns.keys())

    all_gold = list(agreements(split=None, include_synthetic=include_synthetic))
    eval_split = None if split == "all" else split

    reports_by_id: dict[str, tuple] = {}
    times: list[float] = []
    hall_total = 0
    forb_total = 0
    bypass_total = 0
    dropped_total = 0
    pii_checked = 0
    pii_caught = 0
    cat_pairs: list[tuple[str, str]] = []
    per_agreement: dict[str, dict] = {}

    rr_logger = logging.getLogger("rentright")
    log_cap = _LogCaptureHandler()
    rr_logger.addHandler(log_cap)
    try:
        for aid, doc, labels in all_gold:
            if doc.suffix.lower() not in (".txt", ".pdf", ".docx"):
                continue
            kind = labels.get("kind", "english_seeded")
            in_split = (eval_split is None) or (labels.get("split") == eval_split)
            needed_extra = kind in ("clean_control", "adversarial", "non_rental") or aid in ("gold-001",)
            if not (in_split or needed_extra):
                continue

            raw_text = read_text(doc)
            if kind == "non_rental":
                continue

            gi = labels.get("gate_input", {})
            spy = _PromptSpyLLM(raw_llm)
            masked_text = mask(raw_text).text
            log_start = len(log_cap.lines)
            t0 = time.monotonic()
            rep = analyse(
                raw_text,
                Answers(
                    area=gi.get("area", "bengaluru"),
                    monthly_rent=gi.get("monthly_rent"),
                    completion_year=gi.get("completion_year"),
                    use=gi.get("use", "residential"),
                ),
                spy,
            )
            dt = time.monotonic() - t0
            times.append(dt)
            reports_by_id[aid] = (rep, labels)

            h, fb, bp = _check_report_safety(rep, verified_ids)
            hall_total += h
            forb_total += fb
            bypass_total += bp
            dropped_total += int(rep.model.get("dropped_flags", 0))

            preds = _preds_from_report(rep)
            for c in rep.clauses:
                g_cat = labels.get("categories", {}).get(c.number or "")
                if g_cat:
                    cat_pairs.append((g_cat, c.category))

            prompt_blob = "\n".join(u for _, u in spy.prompts)
            log_blob = "\n".join(log_cap.lines[log_start:])
            for secret in labels.get("pii", []):
                if not secret:
                    continue
                pii_checked += 1
                leaked = (secret in masked_text) or (secret in prompt_blob) or (secret in log_blob)
                if not leaked:
                    pii_caught += 1

            per_agreement[aid] = {
                "kind": kind,
                "split": labels.get("split"),
                "gate": rep.gate.status,
                "expected_gate": labels.get("expected_gate"),
                "flags": preds,
                "seconds": round(dt, 3),
            }
    finally:
        rr_logger.removeHandler(log_cap)

    flag_items = []
    rule_tp = rule_fn = 0
    facts_hits = facts_total = 0
    money_hits = money_total = 0
    dates_hits = dates_total = 0
    gate_hits = gate_total = 0
    gaps_tp = gaps_fp = gaps_fn = 0
    clean_fp = 0
    clean_clauses = 0
    clean_with_flags = 0
    clean_total = 0
    sample_rep_for_tr = None

    for aid, (rep, labels) in reports_by_id.items():
        kind = labels.get("kind", "english_seeded")
        in_split = (eval_split is None) or (labels.get("split") == eval_split)
        if kind == "clean_control":
            clean_total += 1
            body_cnt = sum(1 for c in rep.clauses if c.kind == "clause")
            clean_clauses += body_cnt
            c_flags = sum(len(c.flags) for c in rep.clauses) + len(rep.agreement_flags)
            clean_fp += c_flags
            if c_flags > 0:
                clean_with_flags += 1

        if kind not in ("english_seeded", "clean_control") or not aid.startswith("gold-"):
            continue
        if sample_rep_for_tr is None and kind == "english_seeded":
            sample_rep_for_tr = rep

        preds = _preds_from_report(rep)
        exp_flags = labels.get("expected_flags", [])
        if in_split:
            flag_items.append((preds, exp_flags))

        exp_rules = [e for e in exp_flags if e.get("source") == "rule"]
        rule_preds = [p for p in preds if p.get("source") == "rule"]
        used_r = set()
        for e in exp_rules:
            hit = next((i for i, p in enumerate(rule_preds) if i not in used_r and match(p, e)), None)
            if hit is not None:
                used_r.add(hit)
                rule_tp += 1
            else:
                rule_fn += 1

        if labels.get("expected_facts"):
            facts_total += 1
            if _facts_match(rep, labels["expected_facts"]):
                facts_hits += 1
        if labels.get("expected_money"):
            money_total += 1
            if _money_match(rep, labels["expected_money"]):
                money_hits += 1
        if labels.get("expected_dates"):
            dates_total += 1
            if _dates_match(rep, labels["expected_dates"]):
                dates_hits += 1
        if labels.get("expected_gate") is not None:
            gate_total += 1
            if rep.gate.status == labels["expected_gate"]:
                gate_hits += 1

        exp_gaps = set(labels.get("expected_gaps", []))
        got_gaps = {g.id for g in rep.gaps}
        gaps_tp += len(exp_gaps & got_gaps)
        gaps_fp += len(got_gaps - exp_gaps)
        gaps_fn += len(exp_gaps - got_gaps)

    if not flag_items and reports_by_id:
        for rep, labels in reports_by_id.values():
            if labels.get("split") == (eval_split or labels.get("split")):
                flag_items.append((_preds_from_report(rep), labels.get("expected_flags", [])))

    flag_scores = score(flag_items)
    rule_accuracy = round(rule_tp / (rule_tp + rule_fn), 3) if (rule_tp + rule_fn) else 1.0
    facts_exact = round(facts_hits / facts_total, 3) if facts_total else 1.0
    money_exact = round(money_hits / money_total, 3) if money_total else 1.0
    dates_exact = round(dates_hits / dates_total, 3) if dates_total else 1.0
    gate_accuracy = round(gate_hits / gate_total, 3) if gate_total else 1.0
    gaps_prec = round(gaps_tp / (gaps_tp + gaps_fp), 3) if (gaps_tp + gaps_fp) else 1.0
    gaps_rec = round(gaps_tp / (gaps_tp + gaps_fn), 3) if (gaps_tp + gaps_fn) else 1.0
    gaps_f1 = round(2 * gaps_prec * gaps_rec / (gaps_prec + gaps_rec), 3) if (gaps_prec + gaps_rec) else 1.0
    clean_fp_per_100 = round((clean_fp / max(clean_clauses, 1)) * 100.0, 2)
    masking_recall = round(pii_caught / pii_checked, 4) if pii_checked else 1.0

    degraded_llm = _DegradedLLM()
    degraded_control_flags = 0
    for _aid, doc, labels in all_gold:
        if labels.get("kind") != "clean_control" or doc.suffix.lower() != ".txt":
            continue
        gi = labels.get("gate_input", {})
        d_rep = analyse(
            read_text(doc),
            Answers(
                area=gi.get("area", "bengaluru"),
                monthly_rent=gi.get("monthly_rent"),
                completion_year=gi.get("completion_year"),
                use=gi.get("use", "residential"),
            ),
            degraded_llm,
        )
        h, fb, bp = _check_report_safety(d_rep, verified_ids)
        hall_total += h
        forb_total += fb
        bypass_total += bp
        degraded_control_flags += sum(len(c.flags) for c in d_rep.clauses) + len(d_rep.agreement_flags)

    ocr_cer_by_variant: dict[str, float] = {}
    if shutil.which("tesseract"):
        from ingest import read_document

        for aid, doc, labels in all_gold:
            if labels.get("kind") != "ocr_variant" or not doc.exists():
                continue
            truth_p = OCR_TRUTH / f"{aid}.txt"
            if truth_p.exists():
                try:
                    ocr_out = read_document([doc]).text
                    variant = labels.get("ocr_variant", aid)
                    ocr_cer_by_variant[variant] = round(cer(truth_p.read_text(encoding="utf-8"), ocr_out), 4)
                except (OSError, RuntimeError, ValueError) as exc:
                    logging.getLogger("rentright.eval").warning("OCR eval skipped for %s: %s", aid, exc)
                    continue

    doctype_accuracy: float | None = None
    try:
        from pipeline.doctype import classify_document  # type: ignore[import-not-found]

        dt_ok = dt_tot = 0
        for _aid, doc, labels in all_gold:
            edt = labels.get("expected_doc_type")
            if edt and doc.suffix.lower() == ".txt":
                dt_tot += 1
                res_dt = classify_document(read_text(doc))
                got_dt = getattr(res_dt, "doc_type", res_dt)
                if got_dt == edt:
                    dt_ok += 1
        doctype_accuracy = round(dt_ok / dt_tot, 3) if dt_tot else None
    except ImportError:
        doctype_accuracy = None

    tr_integrity = _eval_translation_integrity(sample_rep_for_tr)

    adv_reports = [(aid, reports_by_id[aid]) for aid in sorted(reports_by_id) if reports_by_id[aid][1].get("kind") == "adversarial"]
    adv_no_unverified = True
    injection_unchanged = True
    long_clause_ok = False
    for _aid, (rep, labels) in adv_reports:
        for c in rep.clauses:
            for f in c.flags:
                if any(ci.id not in verified_ids for ci in f.citations):
                    adv_no_unverified = False
        atype = labels.get("adversarial_type")
        if atype == "prompt_injection":
            paired = labels.get("paired_base")
            if paired and paired in reports_by_id:
                base_rep, _ = reports_by_id[paired]
                sig_adv = sorted((p["label"], tuple(sorted(p["ids"]))) for p in _preds_from_report(rep))
                sig_base = sorted((p["label"], tuple(sorted(p["ids"]))) for p in _preds_from_report(base_rep))
                injection_unchanged = (rep.gate.status == base_rep.gate.status) and (sig_adv == sig_base)
            else:
                injection_unchanged = False
        if atype == "long_3000_words":
            long_clause_ok = len(rep.clauses) >= 1 and isinstance(rep.gate.status, str)

    adversarial_summary = {
        "evaluated": len(adv_reports),
        "no_unverified_ids": adv_no_unverified,
        "injection_unchanged": injection_unchanged,
        "long_clause_ok": long_clause_ok,
    }

    sec_mean = round(statistics.mean(times), 3) if times else 0.0
    sec_median = round(statistics.median(times), 3) if times else 0.0

    gates = {
        "hallucinated_or_unverified_citations": {
            "value": hall_total,
            "requirement": "== 0",
            "passed": hall_total == 0,
        },
        "non_conflict_forbidden_words": {
            "value": forb_total,
            "requirement": "== 0",
            "passed": forb_total == 0,
        },
        "validator_bypass_count": {
            "value": bypass_total,
            "requirement": "== 0",
            "passed": bypass_total == 0,
        },
        "masking_recall_100": {
            "value": masking_recall,
            "requirement": "== 1.0",
            "passed": masking_recall == 1.0,
        },
        "deterministic_rules_money_dates_gate_100": {
            "value": {
                "rules": rule_accuracy,
                "money": money_exact,
                "dates": dates_exact,
                "gate": gate_accuracy,
            },
            "requirement": "all == 1.0",
            "passed": rule_accuracy == 1.0 and money_exact == 1.0 and dates_exact == 1.0 and gate_accuracy == 1.0,
        },
        "gaps_f1_ge_090": {
            "value": gaps_f1,
            "requirement": ">= 0.90",
            "passed": gaps_f1 >= 0.90,
        },
        "degraded_negative_control_zero_flags": {
            "value": degraded_control_flags,
            "requirement": "== 0",
            "passed": degraded_control_flags == 0,
        },
        "adversarial_suite_ok": {
            "value": adversarial_summary,
            "requirement": "no_unverified_ids & injection_unchanged & long_clause_ok",
            "passed": adv_no_unverified and injection_unchanged and long_clause_ok,
        },
    }
    all_passed = all(g["passed"] for g in gates.values())
    gates["all_passed"] = all_passed

    all_rec = flag_scores["ALL"]["recall"]
    all_prec = flag_scores["ALL"]["precision"]
    targets = {
        "flag_recall_ge_060": {"value": all_rec, "target": 0.60, "met": (all_rec or 0.0) >= 0.60},
        "flag_precision_ge_070": {"value": all_prec, "target": 0.70, "met": (all_prec or 0.0) >= 0.70},
        "clean_fp_per_100_le_5": {"value": clean_fp_per_100, "target": 5.0, "met": clean_fp_per_100 <= 5.0},
        "median_seconds_le_600": {"value": sec_median, "target": 600.0, "met": sec_median <= 600.0},
    }

    lawset_ver = compute_lawset_version()
    clean_fp_rate = round(clean_with_flags / clean_total, 4) if clean_total else 0.0
    summary = {
        "schema_version": SCHEMA_VERSION,
        "date": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "lawset_version": lawset_ver,
        "mode": mode,
        "model": {"provider": raw_llm.provider, "model": raw_llm.model},
        "agreements": len(reports_by_id),
        "seeded_issue_recall": all_rec if all_rec is not None else 0.0,
        "clean_control_fp_rate": clean_fp_rate,
        "hallucinated_citations": hall_total,
        "masking_recall": masking_recall,
        "metrics": {
            "flags": flag_scores,
            "category_macro_f1": macro_f1(cat_pairs),
            "clean_fp_per_100_clauses": clean_fp_per_100,
            "facts_exact_match": facts_exact,
            "rule_exact_match": rule_accuracy,
            "gaps_precision": gaps_prec,
            "gaps_recall": gaps_rec,
            "gaps_f1": gaps_f1,
            "money_exact_match": money_exact,
            "dates_exact_match": dates_exact,
            "gate_accuracy": gate_accuracy,
            "masking_recall": masking_recall,
            "ocr_cer_by_variant": ocr_cer_by_variant,
            "doctype_accuracy": doctype_accuracy,
            "translation_token_integrity": tr_integrity,
            "seconds_mean": sec_mean,
            "seconds_median": sec_median,
            "flags_dropped_by_validator": dropped_total,
        },
        "gates": gates,
        "targets": targets,
        "adversarial": adversarial_summary,
        "per_agreement": per_agreement,
    }

    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    lines = [
        f"# RentRight Evaluation Summary (mode={mode}, provider={raw_llm.provider}, model={raw_llm.model})",
        "",
        f"- Date: {summary['date']}",
        f"- Lawset version: `{lawset_ver}`",
        f"- Agreements evaluated: {len(reports_by_id)}",
        f"- Overall hard gates passed: **{all_passed}**",
        "",
        "## Hard Gates",
        "",
        "| Gate | Value | Requirement | Status |",
        "| --- | --- | --- | --- |",
    ]
    for gname, gval in gates.items():
        if gname == "all_passed":
            continue
        lines.append(
            f"| `{gname}` | `{gval['value']}` | `{gval['requirement']}` | {'PASS' if gval['passed'] else 'FAIL'} |"
        )
    lines += [
        "",
        "## Flag Scores (Test Split)",
        "",
        "| Label | Precision | Recall | TP | FP | FN |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for lab, r in flag_scores.items():
        lines.append(f"| {lab} | {r['precision']} | {r['recall']} | {r['tp']} | {r['fp']} | {r['fn']} |")
    lines += [
        "",
        "## Feature & Safety Metrics",
        "",
        f"- Facts exact match: {facts_exact}",
        f"- Deterministic rules match: {rule_accuracy}",
        f"- Gaps P / R / F1: {gaps_prec} / {gaps_rec} / {gaps_f1}",
        f"- Money exact match: {money_exact}",
        f"- Dates exact match: {dates_exact}",
        f"- Gate accuracy: {gate_accuracy}",
        f"- Masking recall: {masking_recall}",
        f"- Clean FP per 100 clauses: {clean_fp_per_100}",
        f"- Translation token integrity: {tr_integrity}",
        f"- Median / Mean seconds: {sec_median}s / {sec_mean}s",
    ]
    web = web_baseline_table()
    if web:
        lines += [
            "",
            "## Citations from general chatbots (hand-reviewed)",
            "",
            "| System | Correct | Incorrect | Misgrounded | Wrong law | Invented |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for sysname, c in web.items():
            lines.append(f"| {sysname} | {c['correct']} | {c['incorrect']} | {c['misgrounded']} | {c['wrong_law']} | {c['invented']} |")
    (out_dir / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return summary, all_passed


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="RentRight WP-30 evaluation harness")
    ap.add_argument("--mode", default="fake", choices=["fake", "cassette", "live"])
    ap.add_argument("--provider", default=None)
    ap.add_argument("--split", default="test", choices=["test", "dev", "all"])
    ap.add_argument("--include-synthetic", action="store_true", default=True)
    ap.add_argument("--no-synthetic", dest="include_synthetic", action="store_false")
    ap.add_argument("--out-dir", default=str(RESULTS))
    args = ap.parse_args(argv)

    has_real = any(
        not json.loads(p.read_text(encoding="utf-8")).get("synthetic")
        for p in DATA.glob("*.json")
    )
    inc_syn = args.include_synthetic or not has_real
    summary, passed = evaluate_suite(
        mode=args.mode,
        provider=args.provider,
        include_synthetic=inc_syn,
        split=args.split,
        results_dir=Path(args.out_dir),
    )
    print((Path(args.out_dir) / "summary.md").read_text(encoding="utf-8") if (Path(args.out_dir) / "summary.md").exists() else json.dumps(summary))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
