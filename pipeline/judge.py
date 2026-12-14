"""Constrained LLM judgment of wording-based clauses.

For each clause, the model sees only the law entries and reference patterns retrieved for
its category (Karnataka Rent Act entries only when the gate says the Act applies). Its answer
must cite one of those ids and quote the clause word for word; anything else is dropped.
"""
import logging
import re
from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel

from . import prompts
from .lawset import LawSet, ReferenceSet, default_lawset, default_refset
from .llm import LLMUnavailable, NeedsManualReview
from .models import Flag, GateStatus
from .runtime import check_stop
from .splitter import Clause

log = logging.getLogger("rentright.judge")

STATE = "binding_state_if_act_applies"
Label = Literal["CONFLICTS_WITH_BINDING_LAW", "DEPARTS_FROM_LEGAL_DEFAULT", "DEPARTS_FROM_BENCHMARK",
                "ONE_SIDED_VS_REFERENCE", "NO_ISSUE_FOUND"]

GATE_TEXT = {
    GateStatus.APPLIES: "the Act applies.",
    GateStatus.LIKELY_NOT: "the Act likely does not apply, so its provisions are not listed.",
    GateStatus.DOES_NOT_APPLY: "the Act does not apply, so its provisions are not listed.",
    GateStatus.UNCERTAIN: "not known whether the Act applies, so its provisions are not listed.",
}


class JudgeOut(BaseModel):
    label: Label
    entry_ids: list[str] = []
    reason: str = ""
    evidence: str = ""
    what_it_says: str = ""
    ask: str = ""


def allowed_labels(entry: dict) -> list[str]:
    auth, out = entry["authority_type"], entry.get("parties_can_contract_out", "")
    labels = []
    if auth == "binding_central_mandatory" or (auth == STATE and out not in ("yes",)):
        labels.append("CONFLICTS_WITH_BINDING_LAW")
    if auth == "binding_central_default_rule" or (auth == STATE and out == "yes"):
        labels.append("DEPARTS_FROM_LEGAL_DEFAULT")
    if auth == "benchmark_model_act":
        labels.append("DEPARTS_FROM_BENCHMARK")
    labels.append("ONE_SIDED_VS_REFERENCE")
    return labels


def candidates(category: str, gate: GateStatus, ls: LawSet, rs: ReferenceSet) -> tuple[list[dict], list[dict]]:
    law = [e for e in ls.by_category(category)
           if e["authority_type"] != "research_finding"
           and not (e["authority_type"] == STATE and gate != GateStatus.APPLIES)]
    return law, rs.by_category(category)


def describe(law: list[dict], refs: list[dict]) -> str:
    lines = []
    for e in law:
        lines.append(f"- {e['id']} ({e['act']}, {e['section']}; {e['authority_type']}; allowed labels: "
                     f"{', '.join(allowed_labels(e))})\n  Rule: {e['rule']}\n  Check: {e['check_hint']}")
    for r in refs:
        lines.append(f"- {r['id']} (reference pattern; allowed labels: ONE_SIDED_VS_REFERENCE)\n"
                     f"  Pattern: {r['pattern']}")
    return "\n".join(lines)


def find_evidence(evidence: str, clause_text: str) -> tuple[int, int] | None:
    words = re.findall(r"\w+|[^\w\s]", evidence.replace("“", '"').replace("”", '"').replace("’", "'"))
    words = [w for w in words if w not in ('"', "'")]
    if len(words) < 2:
        return None
    pattern = r"\W*".join(re.escape(w) for w in words)
    m = re.search(pattern, clause_text, re.IGNORECASE)
    return (m.start(), m.end()) if m else None


def judge_clause(
    clause: Clause,
    gate: GateStatus,
    llm,
    ls: LawSet | None = None,
    rs: ReferenceSet | None = None,
    drop_reasons_out: dict[str, int] | None = None,
    skip_entry_ids: set[str] | None = None,
) -> Flag | None:
    ls, rs = ls or default_lawset(), rs or default_refset()
    law, refs = candidates(clause.category, gate, ls, rs)
    if skip_entry_ids:
        law = [e for e in law if e["id"] not in skip_entry_ids]
        refs = [r for r in refs if r["id"] not in skip_entry_ids]
    if not (law or refs):
        return None
    version, system, user = prompts.render(
        "judge", gate=GATE_TEXT[gate], clause_index=clause.index, category=clause.category,
        clause_text=clause.text, candidates=describe(law, refs))
    out = llm.generate_json("judge", version, system, user, JudgeOut)
    if out.label == "NO_ISSUE_FOUND":
        return None
    allowed_ids = {e["id"]: allowed_labels(e) for e in law} | {r["id"]: ["ONE_SIDED_VS_REFERENCE"] for r in refs}
    ids = [i for i in out.entry_ids if i in allowed_ids and out.label in allowed_ids[i]]
    if not ids:
        if drop_reasons_out is not None:
            reason = "label_not_supported"
            for eid in out.entry_ids:
                if ls.get(eid) is None and rs.get(eid) is None:
                    reason = "unknown_provision"
                    break
                e = ls.get(eid)
                if e and e.get("authority_type") == "binding_state_if_act_applies" and gate != GateStatus.APPLIES:
                    reason = "gate_does_not_apply"
                    break
            drop_reasons_out[reason] = drop_reasons_out.get(reason, 0) + 1
        log.info("clause %s: dropped flag citing %s with %s", clause.index, out.entry_ids, out.label)
        return None
    span = find_evidence(out.evidence, clause.text)
    if span is None:
        if drop_reasons_out is not None:
            drop_reasons_out["quote_not_found"] = drop_reasons_out.get("quote_not_found", 0) + 1
        log.info("clause %s: dropped flag, evidence not found verbatim: %r", clause.index, out.evidence[:80])
        return None
    what, ask_q = out.what_it_says.strip(), out.ask.strip()
    hint: tuple[str, str, str] | None = None
    if ids and not ids[0].startswith("REF-") and what and ask_q:
        entry = ls.get(ids[0])
        hint = (what, entry["rule"] if entry else "", ask_q)
    return Flag(out.label, ids, out.reason.strip(), clause.category, "llm", clause.index,
                clause.text[span[0]:span[1]], span, explanation_hint=hint)


def judge_all(
    clauses: list[Clause],
    gate: GateStatus,
    llm,
    on_clause: Callable[[Clause], None] | None = None,
    degraded_out: list[str] | None = None,
    drop_reasons_out: dict[str, int] | None = None,
    skip_by_clause: dict[int, set[str]] | None = None,
) -> tuple[list[Flag], list[int]]:
    flags, review = [], []
    for c in clauses:
        if c.kind != "clause":
            continue
        check_stop()
        try:
            sk = skip_by_clause.get(c.index) if skip_by_clause else None
            f = judge_clause(c, gate, llm, drop_reasons_out=drop_reasons_out, skip_entry_ids=sk)
        except LLMUnavailable as e:
            if degraded_out is None:
                raise
            log.warning("model unavailable during clause judgment; keeping completed work: %s", e)
            degraded_out.append("Model unavailable during wording review; skipped remaining LLM clause checks.")
            break
        except NeedsManualReview:
            review.append(c.index)
            if on_clause:
                on_clause(c)
            continue
        if f:
            flags.append(f)
        if on_clause:
            on_clause(c)
    return flags, review
