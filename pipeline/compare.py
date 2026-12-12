"""Compare two rental agreement reports deterministically for renewals (WP-28).

Derives key-fact diffs (with percent changes), token-level added/removed/reworded
clauses, and newly introduced flags purely from two existing Reports. No LLM calls.
"""
import re

from .report import Report

COMPARE_FIELDS = (
    ("monthly_rent", "Monthly rent"),
    ("deposit", "Security deposit"),
    ("term_months", "Term (months)"),
    ("lock_in_months", "Lock-in (months)"),
    ("tenant_notice_days", "Your notice (days)"),
    ("landlord_notice_days", "Landlord notice (days)"),
    ("escalation_pct", "Annual escalation (%)"),
)

_LEAD_NUM_RX = re.compile(r"^\s*\d{1,2}\s*[.)]\s*")
_TOKEN_RX = re.compile(r"[a-z0-9]+")


def _norm_clause_text(text: str) -> str:
    stripped = _LEAD_NUM_RX.sub("", text or "")
    return " ".join(stripped.split()).lower()


def _tokens(text: str) -> set[str]:
    return set(_TOKEN_RX.findall(_norm_clause_text(text)))


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _fact_diffs(old_rep: Report, new_rep: Report) -> list[dict]:
    ok = old_rep.key_facts
    nk = new_rep.key_facts
    rows: list[dict] = []
    for field, label in COMPARE_FIELDS:
        ov = getattr(ok, field, None)
        nv = getattr(nk, field, None)
        changed = ov != nv
        delta = None
        pct_change = None
        if isinstance(ov, (int, float)) and isinstance(nv, (int, float)):
            delta = round(nv - ov, 2)
            if ov != 0:
                pct_change = round(((nv - ov) / ov) * 100.0, 1)
        rows.append({
            "field": field,
            "label": label,
            "old": ov,
            "new": nv,
            "changed": changed,
            "delta": delta,
            "pct_change": pct_change,
        })
    return rows


def _clause_pool(rep: Report) -> list[dict]:
    out = []
    for c in getattr(rep, "clauses", []):
        if c.kind == "end" or not (c.text or "").strip():
            continue
        out.append({
            "index": c.index,
            "number": c.number,
            "text": c.text,
            "norm": _norm_clause_text(c.text),
            "tokens": _tokens(c.text),
        })
    return out


def _flag_sig_map(rep: Report) -> dict[tuple[str, tuple[str, ...]], dict]:
    sigs: dict[tuple[str, tuple[str, ...]], dict] = {}
    for c in getattr(rep, "clauses", []):
        for f in getattr(c, "flags", []):
            ids = tuple(sorted(ci.id for ci in getattr(f, "citations", [])))
            sig = (f.label, ids)
            sigs.setdefault(sig, {
                "label": f.label,
                "label_text": f.label_text,
                "entry_ids": list(ids),
                "message": f.message,
                "clause": c.number or str(c.index),
            })
    for f in getattr(rep, "agreement_flags", []):
        ids = tuple(sorted(ci.id for ci in getattr(f, "citations", [])))
        sig = (f.label, ids)
        sigs.setdefault(sig, {
            "label": f.label,
            "label_text": f.label_text,
            "entry_ids": list(ids),
            "message": f.message,
            "clause": "Whole agreement",
        })
    return sigs


def compare_reports(old_rep: Report, new_rep: Report) -> dict:
    """Produce a deterministic comparison dict between Old and New agreement Reports."""
    fact_diffs = _fact_diffs(old_rep, new_rep)
    old_c = _clause_pool(old_rep)
    new_c = _clause_pool(new_rep)

    used_old: set[int] = set()
    used_new: set[int] = set()
    reworded: list[dict] = []

    # 1. Exact normalized text match
    for oi, oc in enumerate(old_c):
        for ni, nc in enumerate(new_c):
            if ni in used_new:
                continue
            if oc["norm"] == nc["norm"]:
                used_old.add(oi)
                used_new.add(ni)
                break

    # 2. Best token-similarity pairing for modified/reworded clauses
    pairs: list[tuple[float, int, int]] = []
    for oi, oc in enumerate(old_c):
        if oi in used_old:
            continue
        for ni, nc in enumerate(new_c):
            if ni in used_new:
                continue
            sim = _jaccard(oc["tokens"], nc["tokens"])
            if sim >= 0.45:
                pairs.append((sim, oi, ni))
    pairs.sort(key=lambda x: -x[0])
    for sim, oi, ni in pairs:
        if oi in used_old or ni in used_new:
            continue
        used_old.add(oi)
        used_new.add(ni)
        reworded.append({
            "old_index": old_c[oi]["index"],
            "new_index": new_c[ni]["index"],
            "old_text": old_c[oi]["text"],
            "new_text": new_c[ni]["text"],
            "similarity": round(sim, 2),
        })

    removed = [
        {"index": old_c[oi]["index"], "number": old_c[oi]["number"], "text": old_c[oi]["text"]}
        for oi in range(len(old_c)) if oi not in used_old
    ]
    added = [
        {"index": new_c[ni]["index"], "number": new_c[ni]["number"], "text": new_c[ni]["text"]}
        for ni in range(len(new_c)) if ni not in used_new
    ]

    old_sigs = _flag_sig_map(old_rep)
    new_sigs = _flag_sig_map(new_rep)
    new_flags = [info for sig, info in new_sigs.items() if sig not in old_sigs]
    resolved_flags = [info for sig, info in old_sigs.items() if sig not in new_sigs]

    return {
        "fact_diffs": fact_diffs,
        "added_clauses": added,
        "removed_clauses": removed,
        "reworded_clauses": reworded,
        "new_flags": new_flags,
        "resolved_flags": resolved_flags,
    }
