"""The full analysis: text in, Report out.

masking -> splitting -> (source language -> English) -> categories -> key terms -> applicability gate
-> rule checks -> constrained judgment -> validation -> wording notes -> explanations -> report
"""
import logging
import time
from typing import Callable

from pydantic import BaseModel

from i18n.languages import detect as detect_language
from i18n.languages import get as get_language

from . import gate as gate_mod
from . import rules
from .categorise import categorise
from .explain import explain
from .extract import extract
from .judge import judge_all
from .masking import mask
from .models import Flag, GateInput, GateStatus
from .report import (GATE_TEXT, LABEL_TEXT, SEVERITY, ClauseOut, Explanation, FlagOut, GateOut, KeyFacts,
                     NoteOut, Report, Summary, citation, now, status_for)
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


def analyse(text: str, answers: Answers, llm, translator=None, language: str = "en",
            on_stage: Callable[[str], None] | None = None, current_year: int | None = None) -> Report:
    t0 = time.monotonic()
    stage = on_stage or (lambda s: None)
    problems: list[str] = []

    stage("finding_clauses")
    masked = mask(text)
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
                    c.original_text = c.text
                    c.source_language = source.code
                    c.text = translator.to_english(c.text, source.code)
            on_translation = True
    review = set(categorise(clauses, llm))

    stage("checking_law")
    terms, sources, extract_problems = extract(clauses, llm)
    problems += extract_problems
    gi = GateInput(area=answers.area, monthly_rent=answers.monthly_rent or terms.monthly_rent,
                   completion_year=answers.completion_year, use=answers.use,
                   plinth_area_sqm=answers.plinth_area_sqm, landlord_type=answers.landlord_type,
                   **({"current_year": current_year} if current_year else {}))
    g = gate_mod.evaluate(gi)
    if terms.monthly_rent is None and gi.monthly_rent:
        terms.monthly_rent = gi.monthly_rent

    by_index = {c.index: c for c in clauses}
    rule_flags = rules.run_all(terms, g.status)
    for f in rule_flags:
        idx = sources.get(ENTRY_TERM.get(f.entry_ids[0], ""))
        if idx is None:
            idx = next((c.index for c in clauses if c.kind == "clause" and c.category == f.category), None)
        f.clause_index = idx
    llm_flags, judge_review = judge_all(clauses, g.status, llm)
    review |= set(judge_review)

    ruled = {(f.clause_index, e) for f in rule_flags for e in f.entry_ids}
    llm_flags = [f for f in llm_flags if not any((f.clause_index, e) in ruled for e in f.entry_ids)]

    flags_by_clause: dict[int | None, list[FlagOut]] = {}
    dropped = 0
    for f in rule_flags + llm_flags:
        v = validate(Flag(f.label, f.entry_ids, f.message, f.category if f.source == "llm" else None), g.status)
        if not v.ok:
            dropped += 1
            log.warning("dropped flag %s %s: %s", f.label, f.entry_ids, v.errors)
            continue
        clause = by_index.get(f.clause_index)
        ex = explain(f, clause.text if clause else None, llm if f.source == "llm" else None)
        doc_span = None
        if f.span and clause and clause.original_text is None:
            doc_span = (masked.to_original(clause.start + f.span[0]), masked.to_original(clause.start + f.span[1]))
        flags_by_clause.setdefault(f.clause_index, []).append(FlagOut(
            label=f.label, label_text=LABEL_TEXT[f.label], severity=SEVERITY[f.label], source=f.source,
            message=f.message, citations=[citation(e) for e in f.entry_ids],
            explanation=Explanation(**ex.__dict__), evidence=f.evidence, span=f.span, doc_span=doc_span))

    out_clauses = []
    for c in clauses:
        fl = sorted(flags_by_clause.get(c.index, []), key=lambda x: -x.severity)
        notes = [NoteOut(phrase=n.phrase, why=n.why, span=(n.start, n.end))
                 for n in find_vague(c.text, c.index)] if c.kind == "clause" else []
        out_clauses.append(ClauseOut(index=c.index, number=c.number, kind=c.kind, category=c.category,
                                     text=c.text, original_text=c.original_text,
                                     source_language=c.source_language,
                                     start=masked.to_original(c.start), end=masked.to_original(c.end),
                                     status=status_for(fl, notes), flags=fl, notes=notes,
                                     needs_manual_review=c.index in review))
    if review:
        problems.append(f"{len(review)} clause(s) could not be checked automatically; read them yourself.")

    body = [c for c in out_clauses if c.kind == "clause"]
    summary = Summary(attention=sum(c.status == "attention" for c in body),
                      noting=sum(c.status == "noting" for c in body),
                      standard=sum(c.status in ("standard", "note") for c in body),
                      notes=sum(len(c.notes) for c in body))
    months = round(terms.deposit / terms.monthly_rent, 1) if terms.deposit and terms.monthly_rent else None
    kf = KeyFacts(monthly_rent=terms.monthly_rent, deposit=terms.deposit, deposit_months=months,
                  start_date=terms.start_date, end_date=terms.end_date, term_months=terms.term_months,
                  lock_in_months=terms.lock_in_months, tenant_notice_days=terms.tenant_notice_days,
                  landlord_notice_days=terms.landlord_notice_days, escalation_pct=terms.escalation_pct,
                  renewal=terms.renewal, renewal_notice_days=terms.renewal_notice_days,
                  late_fee_annual_pct=terms.late_fee_annual_pct, brokerage=terms.brokerage)
    report = Report(created_at=now(), language="en",
                    gate=GateOut(status=g.status.value, text=GATE_TEXT[g.status.value], reasons=g.reasons),
                    summary=summary, key_facts=kf, clauses=out_clauses,
                    agreement_flags=flags_by_clause.get(None, []), problems=problems,
                    analysed_on_translation=on_translation,
                    masking_counts=dict(masked.counts),
                    model={"provider": getattr(llm, "provider", "?"), "model": getattr(llm, "model", "?"),
                           "calls": getattr(llm, "calls", 0), "dropped_flags": dropped})
    if answers.area == "other":
        report.scope_note = SCOPE_NOTE
    cloud_llm = getattr(llm, "provider", "") == "gemini"
    cloud_tr = getattr(translator, "name", "") == "gemini"
    if cloud_llm or cloud_tr:
        report.cloud_provider_used = True
        report.problems.append("Notice: text left this laptop (masked) because a cloud provider was used.")
    if language != "en":
        stage("translating")
        name = get_language(language).english_name
        if translator is None:
            report.problems.append(f"{name} translation is not set up, so the report is in English.")
        else:
            report = translator.translate_report(report, language)
    report.seconds = round(time.monotonic() - t0, 1)
    stage("done")
    return report


__all__ = ["Answers", "analyse", "STAGES", "Clause", "GateStatus"]
