"""The full analysis: text in, Report out.

masking -> splitting -> (source language -> English) -> categories -> key terms -> applicability gate
-> rule checks -> constrained judgment -> validation -> wording notes -> explanations -> report
"""
import logging
import math
import time
from collections.abc import Callable
from dataclasses import asdict

from pydantic import BaseModel

from i18n.languages import detect as detect_language
from i18n.languages import get as get_language

from . import gate as gate_mod
from . import rules
from .categorise import BATCH as CAT_BATCH
from .categorise import categorise
from .dates import build_key_dates
from .doctype import classify_document, detect_missing_pages
from .explain import explain
from .extract import extract
from .gaps import detect_gaps
from .judge import judge_all
from .lawset import compute_lawset_version
from .llm import LLMUnavailable
from .masking import mask
from .models import Flag, GateInput, GateStatus, Terms
from .money import build_money_view, money_at_stake_for_flag
from .myths import report_myth_cards
from .negotiation import build_negotiation_kit
from .offline_facts import extract_offline_facts
from .report import (
    DEGRADED_BANNER,
    GATE_TEXT,
    PENDING_VERIFICATION_NOTE,
    SEVERITY,
    ClauseOut,
    Explanation,
    FlagOut,
    GateOut,
    KeyFacts,
    NoteOut,
    Report,
    SafetyReceipt,
    Summary,
    build_priorities,
    build_which_law_card,
    citation,
    label_text_for,
    now,
    status_for,
)
from .runtime import STOP_CHECK, check_stop
from .splitter import Clause, split
from .validator import validate
from .wording import find_vague

log = logging.getLogger("rentright.run")

STAGES = ("reading_pages", "finding_clauses", "checking_law", "translating", "done")
# Which extracted term a rule flag comes from, to attach it to the right clause.
ENTRY_TERM = {"MTA-11-1": "deposit", "TPA-107": "term", "RA-17-49": "term", "TPA-106": "notice",
              "KRA-16": "late_fee", "KRA-R20": "brokerage", "KRA-47": "repair", "MTA-15-2-6": "repair",
              "TPA-116-MTA-23": "holdover"}


class Answers(BaseModel):
    """The tenant's three answers (plus optional details)."""
    area: str = "bengaluru"            # bengaluru | other_corporation | city_municipal_council | other
    completion_year: int | None = None
    use: str = "residential"           # residential | commercial | other_non_residential
    monthly_rent: float | None = None  # if omitted, taken from the agreement
    landlord_type: str = "private"
    plinth_area_sqm: float | None = None


SCOPE_NOTE = ("The law checked here is Karnataka state law and central law that applies across India. "
              "If the house is in another state, that state's own rent law was not checked.")


def _build_clauses(
    clauses: list[Clause],
    flags_by_clause: dict[int | None, list[FlagOut]],
    notes_by_clause: dict[int, list[NoteOut]],
    masked,
    review: set[int],
) -> list[ClauseOut]:
    out_clauses = []
    for c in clauses:
        fl = sorted(flags_by_clause.get(c.index, []), key=lambda x: -x.severity)
        notes = notes_by_clause.get(c.index, [])
        out_clauses.append(ClauseOut(
            index=c.index, number=c.number, kind=c.kind, category=c.category,
            text=c.text, original_text=c.original_text,
            source_language=c.source_language,
            start=masked.to_original(c.start), end=masked.to_original(c.end),
            status=status_for(fl, notes), flags=fl, notes=notes,
            needs_manual_review=c.index in review,
        ))
    return out_clauses


def _summary_for(out_clauses: list[ClauseOut], gaps_count: int = 0) -> Summary:
    body = [c for c in out_clauses if c.kind == "clause"]
    return Summary(
        attention=sum(c.status == "attention" for c in body),
        attention_pending=sum(
            c.status == "attention" and any(f.verification_pending for f in c.flags) for c in body
        ),
        noting=sum(c.status == "noting" for c in body),
        standard=sum(c.status in ("standard", "note") for c in body),
        notes=sum(len(c.notes) for c in body),
        gaps_count=gaps_count,
    )


def _key_facts_for(terms) -> KeyFacts:
    months = round(terms.deposit / terms.monthly_rent, 1) if terms.deposit and terms.monthly_rent else None
    return KeyFacts(
        monthly_rent=terms.monthly_rent, deposit=terms.deposit, deposit_months=months,
        start_date=terms.start_date, end_date=terms.end_date, term_months=terms.term_months,
        lock_in_months=terms.lock_in_months, tenant_notice_days=terms.tenant_notice_days,
        landlord_notice_days=terms.landlord_notice_days, escalation_pct=terms.escalation_pct,
        renewal=terms.renewal, renewal_notice_days=terms.renewal_notice_days,
        late_fee_annual_pct=terms.late_fee_annual_pct, brokerage=terms.brokerage,
    )


def analyse(
    text: str,
    answers: Answers,
    llm,
    translator=None,
    language: str = "en",
    on_stage: Callable[[str], None] | None = None,
    on_progress: Callable[[str, int, int], None] | None = None,
    on_partial: Callable[[Report], None] | None = None,
    should_stop: Callable[[], str | None] | None = None,
    current_year: int | None = None,
    state_out: dict | None = None,
    low_conf_words: list[dict] | None = None,
) -> Report:
    t0 = time.monotonic()
    tok = STOP_CHECK.set(should_stop) if should_stop else None
    try:
        return _analyse_inner(
            t0, text, answers, llm, translator, language,
            on_stage, on_progress, on_partial, current_year, state_out, low_conf_words,
        )
    finally:
        if tok is not None:
            STOP_CHECK.reset(tok)


def _analyse_inner(
    t0: float,
    text: str,
    answers: Answers,
    llm,
    translator,
    language: str,
    on_stage: Callable[[str], None] | None,
    on_progress: Callable[[str, int, int], None] | None,
    on_partial: Callable[[Report], None] | None,
    current_year: int | None,
    state_out: dict | None = None,
    low_conf_words: list[dict] | None = None,
) -> Report:
    def report_progress(stage_name: str, done_val: int, total_val: int) -> None:
        if on_stage:
            on_stage(stage_name)
        if on_progress:
            on_progress(stage_name, done_val, total_val)

    problems: list[str] = []
    check_stop()
    report_progress("finding_clauses", 0, 1)

    from .doctype import NotRentalDocumentError

    masked = mask(text)
    doc_check = classify_document(masked.text)
    if doc_check.doc_type == "not_rental":
        raise NotRentalDocumentError(doc_check.likely_kind, doc_check.banner)
    missing_pages_warn = detect_missing_pages(masked.text)
    clauses = split(masked.text, llm)
    on_translation = False
    source = detect_language(masked.text)
    if source is not None:
        if translator is None:
            problems.append(f"This agreement is mostly in {source.english_name}, but no "
                            f"{source.english_name}-to-English translator is set up, so the analysis may miss issues.")
        else:
            for c in clauses:
                if source.share_of(c.text) > 0.3:
                    check_stop()
                    c.original_text = c.text
                    c.source_language = source.code
                    c.text = translator.to_english(c.text, source.code)
            on_translation = True

    body_clauses = [c for c in clauses if c.kind == "clause"]
    n_batches = max(1, math.ceil(len(body_clauses) / CAT_BATCH)) if body_clauses else 0
    done = 0
    total = max(1, n_batches + 1 + len(body_clauses))

    def _on_batch(_b_idx: int, _b_tot: int) -> None:
        nonlocal done
        done += 1
        report_progress("finding_clauses", done, total)

    degraded_reasons: list[str] = []
    review = set(categorise(clauses, llm, on_batch=_on_batch, degraded_out=degraded_reasons))

    check_stop()
    report_progress("checking_law", done, total)
    offline = extract_offline_facts(clauses)
    try:
        if degraded_reasons:
            raise LLMUnavailable(degraded_reasons[-1])
        terms, sources, extract_problems = extract(clauses, llm)
    except LLMUnavailable as e:
        if not degraded_reasons:
            degraded_reasons.append(str(e) or "model unavailable")
        terms, sources = offline.terms, offline.sources
        extract_problems = ["Key terms were read using offline pattern matching because the model was unavailable."]
    problems += extract_problems
    done += 1
    report_progress("checking_law", done, total)

    typed_rent = answers.monthly_rent
    agree_rent = terms.monthly_rent
    gate_rent = typed_rent if typed_rent is not None else agree_rent
    rent_source = "typed" if typed_rent is not None else ("agreement" if agree_rent is not None else "none")
    rent_conflict: dict | None = None
    confirm_items: list[dict] = []
    if not degraded_reasons:
        for fname in (
            "monthly_rent", "deposit", "term_months", "lock_in_months",
            "tenant_notice_days", "landlord_notice_days", "escalation_pct", "brokerage",
        ):
            mv = getattr(terms, fname)
            pv = getattr(offline.terms, fname)
            if mv is None or pv is None:
                continue
            disagree = (
                abs(float(mv) - float(pv)) / max(abs(float(pv)), 1.0) > 0.05
                if fname in {"monthly_rent", "deposit", "brokerage", "escalation_pct"}
                else mv != pv
            )
            if disagree:
                confirm_items.append({
                    "field": fname,
                    "reason": "model_vs_pattern",
                    "model_value": mv,
                    "pattern_value": pv,
                    "message": f"Model read {mv} for {fname}, while pattern found {pv}. Please confirm.",
                })
    if (
        typed_rent is not None
        and agree_rent is not None
        and abs(typed_rent - agree_rent) / max(agree_rent, 1.0) > 0.05
    ):
        pct_diff = round(abs(typed_rent - agree_rent) / agree_rent * 100.0, 1)
        rent_conflict = {
            "typed_rent": typed_rent,
            "agreement_rent": agree_rent,
            "pct_diff": pct_diff,
        }
        msg = (
            f"You entered Rs {typed_rent:,.0f}, while the agreement says Rs {agree_rent:,.0f}. "
            "Rule checks used the agreement's figure; please confirm."
        )
        confirm_items.append({
            "field": "monthly_rent",
            "reason": "rent_conflict",
            "typed_rent": typed_rent,
            "agreement_rent": agree_rent,
            "message": msg,
        })
        problems.append(msg)
    if low_conf_words:
        for fname in (
            "monthly_rent", "deposit", "term_months", "lock_in_months",
            "tenant_notice_days", "landlord_notice_days", "escalation_pct",
            "brokerage", "start_date", "end_date",
        ):
            val = getattr(terms, fname, None)
            if val is None:
                continue
            needle = str(round(val)) if isinstance(val, (int, float)) else str(val)
            if not needle:
                continue
            for lc in low_conf_words:
                digits = "".join(ch for ch in str(lc.get("word", "")) if ch.isdigit())
                if digits and (needle == digits or (len(needle) >= 3 and needle in digits)):
                    conf_val = float(lc.get("conf", 0.0))
                    confirm_items.append({
                        "field": fname,
                        "reason": "low_conf_ocr",
                        "model_value": val,
                        "ocr_confidence": conf_val,
                        "message": (
                            f"Value {val} for {fname.replace('_', ' ')} came from low-confidence OCR "
                            f"(confidence {conf_val:.0f}%); please confirm."
                        ),
                    })
                    break

    gi = GateInput(area=answers.area, monthly_rent=gate_rent,
                   completion_year=answers.completion_year, use=answers.use,
                   plinth_area_sqm=answers.plinth_area_sqm, landlord_type=answers.landlord_type,
                   **({"current_year": current_year} if current_year else {}))
    g = gate_mod.evaluate(gi)
    gate_out = GateOut(status=g.status.value, text=GATE_TEXT[g.status.value], reasons=g.reasons)
    which_law = build_which_law_card(gate_out, rent_source)

    by_index = {c.index: c for c in clauses}
    notes_by_clause: dict[int, list[NoteOut]] = {
        c.index: [
            NoteOut(phrase=n.phrase, why=n.why, span=(n.start, n.end))
            for n in find_vague(c.text, c.index)
        ] if c.kind == "clause" else []
        for c in clauses
    }

    rule_flags = rules.run_all(terms, g.status)
    gaps_res = detect_gaps(clauses, terms=terms)
    money_view = build_money_view(terms, clauses=clauses, sources=sources)
    date_events = build_key_dates(terms)
    myth_cards = report_myth_cards(clauses)
    for f in rule_flags:
        idx = sources.get(ENTRY_TERM.get(f.entry_ids[0], ""))
        if idx is None:
            idx = next((c.index for c in clauses if c.kind == "clause" and c.category == f.category), None)
        f.clause_index = idx

    # Build and emit deterministic partial report before LLM judging starts
    partial_flags: dict[int | None, list[FlagOut]] = {}
    for f in rule_flags:
        v = validate(Flag(f.label, f.entry_ids, f.message, None), g.status)
        if not v.ok:
            continue
        clause = by_index.get(f.clause_index)
        ex = explain(f, clause.text if clause else None, None)
        cites = [citation(e) for e in f.entry_ids]
        ltext, pending = label_text_for(f.label, cites)
        partial_flags.setdefault(f.clause_index, []).append(FlagOut(
            label=f.label, label_text=ltext, severity=SEVERITY[f.label], source=f.source,
            message=f.message, citations=cites,
            explanation=Explanation(**ex.__dict__), evidence=f.evidence, span=f.span, doc_span=None,
            verification_pending=pending,
            verification_note=(PENDING_VERIFICATION_NOTE if pending else None),
            money_at_stake=money_at_stake_for_flag(f.entry_ids, terms),
        ))
    if on_partial:
        partial_clauses = _build_clauses(clauses, partial_flags, notes_by_clause, masked, review)
        partial_rep = Report(
            created_at=now(), language="en",
            mode=("degraded" if degraded_reasons else "full"),
            degraded_reasons=list(degraded_reasons),
            degraded_banner=(DEGRADED_BANNER if degraded_reasons else None),
            gate=gate_out, which_law=which_law, rent_conflict=rent_conflict, confirm_items=list(confirm_items),
            summary=_summary_for(partial_clauses, len(gaps_res.shown)), key_facts=_key_facts_for(terms),
            clauses=partial_clauses, agreement_flags=partial_flags.get(None, []),
            gaps=list(gaps_res.shown), gaps_heading=gaps_res.heading, gaps_note=gaps_res.missing_pages_note,
            money=list(money_view.lines), money_note=money_view.note,
            dates=list(date_events),
            myths=list(myth_cards),
            priorities=[],
            doc_type=doc_check.doc_type,
            doc_type_banner=doc_check.banner,
            missing_pages_warnings=list(missing_pages_warn),
            problems=list(problems), analysed_on_translation=on_translation,
            partial=True, masking_counts=dict(masked.counts),
            model={"provider": getattr(llm, "provider", "?"), "model": getattr(llm, "model", "?"),
                   "lawset_version": compute_lawset_version()},
        )
        if answers.area == "other":
            partial_rep.scope_note = SCOPE_NOTE
        on_partial(partial_rep)

    def _on_judge_clause(_clause: Clause) -> None:
        nonlocal done
        done += 1
        report_progress("checking_law", done, total)

    ruled = {(f.clause_index, e) for f in rule_flags for e in f.entry_ids}
    ruled_by_clause: dict[int, set[str]] = {}
    for f in rule_flags:
        if f.clause_index is not None:
            ruled_by_clause.setdefault(f.clause_index, set()).update(f.entry_ids)

    drop_reasons: dict[str, int] = {}
    if degraded_reasons:
        llm_flags, judge_review = [], set()
    else:
        llm_flags, judge_review = judge_all(
            clauses, g.status, llm, on_clause=_on_judge_clause,
            degraded_out=degraded_reasons, drop_reasons_out=drop_reasons,
            skip_by_clause=ruled_by_clause,
        )
    review |= set(judge_review)

    llm_flags = [f for f in llm_flags if not any((f.clause_index, e) in ruled for e in f.entry_ids)]

    valid_flags: list[Flag] = []
    dropped = sum(drop_reasons.values())
    for f in rule_flags + llm_flags:
        v = validate(Flag(f.label, f.entry_ids, f.message, f.category if f.source == "llm" else None), g.status)
        if not v.ok:
            dropped += 1
            err_s = " ".join(v.errors).lower()
            if "not in the law set" in err_s or "not in the reference" in err_s:
                rk = "unknown_provision"
            elif "gate says" in err_s:
                rk = "gate_does_not_apply"
            else:
                rk = "label_not_supported"
            drop_reasons[rk] = drop_reasons.get(rk, 0) + 1
            log.warning("dropped flag %s %s: %s", f.label, f.entry_ids, v.errors)
            continue
        valid_flags.append(f)

    total += len(valid_flags) + (1 if language != "en" else 0)
    flags_by_clause: dict[int | None, list[FlagOut]] = {}
    for f in valid_flags:
        check_stop()
        clause = by_index.get(f.clause_index)
        use_llm_explain = llm if (f.source == "llm" and not degraded_reasons) else None
        try:
            ex = explain(f, clause.text if clause else None, use_llm_explain)
        except LLMUnavailable as e:
            degraded_reasons.append(str(e) or "model unavailable")
            ex = explain(f, clause.text if clause else None, None)
        doc_span = None
        if f.span and clause and clause.original_text is None:
            doc_span = (masked.to_original(clause.start + f.span[0]), masked.to_original(clause.start + f.span[1]))
        cites = [citation(e) for e in f.entry_ids]
        ltext, pending = label_text_for(f.label, cites)
        flags_by_clause.setdefault(f.clause_index, []).append(FlagOut(
            label=f.label, label_text=ltext, severity=SEVERITY[f.label], source=f.source,
            message=f.message, citations=cites,
            explanation=Explanation(**ex.__dict__), evidence=f.evidence, span=f.span, doc_span=doc_span,
            verification_pending=pending,
            verification_note=(PENDING_VERIFICATION_NOTE if pending else None),
            money_at_stake=money_at_stake_for_flag(f.entry_ids, terms)))
        done += 1
        report_progress("checking_law", done, total)

    out_clauses = _build_clauses(clauses, flags_by_clause, notes_by_clause, masked, review)
    if review:
        problems.append(f"{len(review)} clause(s) could not be checked automatically; read them yourself.")

    if state_out is not None:
        state_out["terms"] = asdict(terms)
        state_out["sources"] = dict(sources)
        state_out["answers"] = answers.model_dump()

    priorities = build_priorities(out_clauses, flags_by_clause.get(None, []), gaps_res.shown)
    lawset_ver = compute_lawset_version()
    cloud_llm = getattr(llm, "provider", "") == "gemini"
    cloud_tr = getattr(translator, "name", "") == "gemini"
    receipt = SafetyReceipt(
        model_name=str(getattr(llm, "model", "?")),
        runtime_location=("cloud provider used" if (cloud_llm or cloud_tr) else "on this laptop"),
        masking_counts=dict(masked.counts),
        suggestions_generated=len(valid_flags) + dropped,
        blocked_count=dropped,
        blocked_reason_counts=dict(drop_reasons),
        citations_shown=sum(len(f.entry_ids) for f in valid_flags),
        all_citations_resolve=True,
        quotes_verified=sum(1 for f in valid_flags if f.source == "llm"),
        lawset_version=lawset_ver,
    )
    mode = "degraded" if degraded_reasons else "full"
    report = Report(created_at=now(), language="en",
                    mode=mode,
                    degraded_reasons=degraded_reasons,
                    degraded_banner=(DEGRADED_BANNER if mode == "degraded" else None),
                    gate=gate_out, which_law=which_law, rent_conflict=rent_conflict, confirm_items=confirm_items,
                    summary=_summary_for(out_clauses, len(gaps_res.shown)), key_facts=_key_facts_for(terms), clauses=out_clauses,
                    agreement_flags=flags_by_clause.get(None, []),
                    gaps=gaps_res.shown, gaps_heading=gaps_res.heading, gaps_note=gaps_res.missing_pages_note,
                    money=money_view.lines, money_note=money_view.note,
                    dates=date_events,
                    myths=myth_cards,
                    fact_sources=dict(sources),
                    priorities=priorities,
                    doc_type=doc_check.doc_type,
                    doc_type_banner=doc_check.banner,
                    missing_pages_warnings=list(missing_pages_warn),
                    receipt=receipt,
                    problems=problems,
                    analysed_on_translation=on_translation,
                    masking_counts=dict(masked.counts),
                    model={"provider": getattr(llm, "provider", "?"), "model": getattr(llm, "model", "?"),
                           "calls": getattr(llm, "calls", 0), "dropped_flags": dropped,
                           "lawset_version": lawset_ver})
    report.negotiation = build_negotiation_kit(report)
    if answers.area == "other":
        report.scope_note = SCOPE_NOTE
    if cloud_llm or cloud_tr:
        report.cloud_provider_used = True
        report.problems.append("Notice: text left this laptop (masked) because a cloud provider was used.")
    if language != "en":
        check_stop()
        report_progress("translating", done, total)
        name = get_language(language).english_name
        if translator is None:
            report.problems.append(f"{name} translation is not set up, so the report is in English.")
        else:
            report = translator.translate_report(report, language)
        done += 1
    report.seconds = round(time.monotonic() - t0, 1)
    report_progress("done", total, total)
    return report


def recompute_report_facts(
    base_report: Report,
    terms_data: dict,
    answers: Answers,
    updates: dict,
    sources: dict[str, int] | None = None,
    current_year: int | None = None,
) -> tuple[Report, dict]:
    """Re-run ONLY deterministic stages after tenant edits facts (zero LLM calls)."""
    import copy
    from datetime import date, timedelta

    from .dates import add_months_clamped

    rep = copy.deepcopy(base_report)
    td = dict(terms_data or {})
    src = dict(sources or rep.fact_sources or {})
    edited = list(rep.edited_facts)

    for field_name, new_val in updates.items():
        old_val = td.get(field_name)
        if old_val != new_val:
            td[field_name] = new_val
            edited = [e for e in edited if e.get("field") != field_name]
            edited.append({"field": field_name, "old_value": old_val, "new_value": new_val})

    if ("start_date" in updates or "term_months" in updates) and td.get("start_date") and td.get("term_months"):
        sd = date.fromisoformat(td["start_date"])
        td["end_date"] = (add_months_clamped(sd, int(td["term_months"])) - timedelta(days=1)).isoformat()

    terms = Terms(**{k: v for k, v in td.items() if k in Terms.__dataclass_fields__})
    typed_rent = answers.monthly_rent
    agree_rent = terms.monthly_rent
    if "monthly_rent" in updates and agree_rent is not None:
        gate_rent = agree_rent
        rent_source = "agreement"
    else:
        gate_rent = typed_rent if typed_rent is not None else agree_rent
        rent_source = "typed" if typed_rent is not None else ("agreement" if agree_rent is not None else "none")

    gi = GateInput(
        area=answers.area,
        monthly_rent=gate_rent,
        completion_year=answers.completion_year,
        use=answers.use,
        plinth_area_sqm=answers.plinth_area_sqm,
        landlord_type=answers.landlord_type,
        **({"current_year": current_year} if current_year else {}),
    )
    g = gate_mod.evaluate(gi)
    gate_out = GateOut(status=g.status.value, text=GATE_TEXT[g.status.value], reasons=g.reasons)
    which_law = build_which_law_card(gate_out, rent_source)

    clauses_stub = [
        Clause(index=c.index, number=c.number, kind=c.kind, text=c.text,
               start=c.start, end=c.end, category=c.category)
        for c in rep.clauses
    ]
    by_index = {c.index: c for c in rep.clauses}
    rule_flags = rules.run_all(terms, g.status)
    for f in rule_flags:
        idx = src.get(ENTRY_TERM.get(f.entry_ids[0], ""))
        if idx is None:
            idx = next((c.index for c in clauses_stub if c.kind == "clause" and c.category == f.category), None)
        f.clause_index = idx

    rule_by_clause: dict[int | None, list[FlagOut]] = {}
    ruled_pairs: set[tuple[int | None, str]] = set()
    for f in rule_flags:
        v = validate(Flag(f.label, f.entry_ids, f.message, None), g.status)
        if not v.ok:
            continue
        for e in f.entry_ids:
            ruled_pairs.add((f.clause_index, e))
        cl = by_index.get(f.clause_index)
        ex = explain(f, cl.text if cl else None, None)
        cites = [citation(e) for e in f.entry_ids]
        ltext, pending = label_text_for(f.label, cites)
        rule_by_clause.setdefault(f.clause_index, []).append(FlagOut(
            label=f.label,
            label_text=ltext,
            severity=SEVERITY[f.label],
            source="rule",
            message=f.message,
            citations=cites,
            explanation=Explanation(**ex.__dict__),
            evidence=f.evidence,
            span=f.span,
            doc_span=None,
            verification_pending=pending,
            verification_note=(PENDING_VERIFICATION_NOTE if pending else None),
            money_at_stake=money_at_stake_for_flag(f.entry_ids, terms),
        ))

    new_clauses: list[ClauseOut] = []
    for c in rep.clauses:
        kept_llm = [
            f.model_copy(update={"money_at_stake": money_at_stake_for_flag([ci.id for ci in f.citations], terms)})
            for f in c.flags
            if f.source == "llm" and not any((c.index, ci.id) in ruled_pairs for ci in f.citations)
        ]
        merged = rule_by_clause.get(c.index, []) + kept_llm
        new_clauses.append(c.model_copy(update={
            "flags": merged,
            "status": status_for(merged, c.notes),
        }))

    kept_agree_llm = [
        f.model_copy(update={"money_at_stake": money_at_stake_for_flag([ci.id for ci in f.citations], terms)})
        for f in rep.agreement_flags
        if f.source == "llm" and not any((None, ci.id) in ruled_pairs for ci in f.citations)
    ]
    new_agree_flags = rule_by_clause.get(None, []) + kept_agree_llm

    gaps_res = detect_gaps(clauses_stub)
    money_view = build_money_view(terms, clauses=clauses_stub, sources=src)
    date_events = build_key_dates(terms)
    priorities = build_priorities(new_clauses, new_agree_flags, gaps_res.shown)

    edited_fields = {e["field"] for e in edited}
    new_confirm = [it for it in rep.confirm_items if it.get("field") not in edited_fields]
    if "monthly_rent" in edited_fields:
        rep.rent_conflict = None

    rep.gate = gate_out
    rep.which_law = which_law
    rep.confirm_items = new_confirm
    rep.edited_facts = edited
    rep.clauses = new_clauses
    rep.agreement_flags = new_agree_flags
    rep.key_facts = _key_facts_for(terms)
    rep.summary = _summary_for(new_clauses, len(gaps_res.shown))
    rep.gaps = gaps_res.shown
    rep.money = money_view.lines
    rep.dates = date_events
    rep.priorities = priorities
    rep.negotiation = build_negotiation_kit(rep)
    return rep, td


__all__ = ["STAGES", "Answers", "Clause", "GateStatus", "analyse", "recompute_report_facts"]
