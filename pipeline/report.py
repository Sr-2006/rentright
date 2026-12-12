"""The report a tenant sees, as Pydantic models (serialised to JSON for the API and web app)."""
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel

from .lawset import default_lawset, default_refset

LAW_TEXT_DIR = Path(__file__).resolve().parent.parent / "data" / "law_text"

LABEL_TEXT = {
    "CONFLICTS_WITH_BINDING_LAW": "Conflicts with law",
    "ONE_SIDED_VS_REFERENCE": "One-sided",
    "DEPARTS_FROM_LEGAL_DEFAULT": "Differs from the legal default",
    "DEPARTS_FROM_BENCHMARK": "Differs from the model-law benchmark",
}
LABEL_TEXT_PENDING = {
    "CONFLICTS_WITH_BINDING_LAW": "May conflict with law (lawyer check pending)",
    "ONE_SIDED_VS_REFERENCE": "One-sided (lawyer check pending)",
    "DEPARTS_FROM_LEGAL_DEFAULT": "May differ from the legal default (lawyer check pending)",
    "DEPARTS_FROM_BENCHMARK": "Differs from the model-law benchmark (lawyer check pending)",
}
PENDING_VERIFICATION_NOTE = "We have not yet had this provision checked by a lawyer."
LABEL_LEGEND = {
    "CONFLICTS_WITH_BINDING_LAW": (
        "Does not match a binding rule in the law set that parties cannot override by agreement."
    ),
    "ONE_SIDED_VS_REFERENCE": (
        "Unusual or lopsided compared with a fairness reference pattern; not a statute rule."
    ),
    "DEPARTS_FROM_LEGAL_DEFAULT": (
        "Differs from a default rule in the law that the parties are allowed to change in writing."
    ),
    "DEPARTS_FROM_BENCHMARK": (
        "Differs from the national Model Tenancy Act benchmark, which Karnataka has not adopted."
    ),
}
SEVERITY = {"CONFLICTS_WITH_BINDING_LAW": 3, "ONE_SIDED_VS_REFERENCE": 2,
            "DEPARTS_FROM_LEGAL_DEFAULT": 1, "DEPARTS_FROM_BENCHMARK": 1}
GATE_TEXT = {
    "applies": "The Karnataka Rent Act applies to these premises.",
    "likely_does_not_apply": "The Karnataka Rent Act likely does not apply to these premises, so general law is used.",
    "does_not_apply": "The Karnataka Rent Act does not apply to these premises, so general law is used.",
    "uncertain": "It is not certain whether the Karnataka Rent Act applies, so only general law is used for the flags.",
}
DISCLAIMER = ("This is information, not legal advice. For a dispute, contact a lawyer or the District Legal "
              "Services Authority, which offers free legal aid.")
NOTIFICATIONS_NOTE = "Government exemption notifications under the Karnataka Rent Act were not checked."
DEGRADED_BANNER = ("The explanation model was not available, so this check covers numbers, "
                   "missing items and wording only.")
MONEY_NOTE = "These figures use only what the agreement says. They are not a prediction."


class Citation(BaseModel):
    id: str
    kind: str                 # "law" | "reference"
    title: str                # "Transfer of Property Act, 1882, s.106" or the pattern
    source_url: str | None = None
    verify: bool = False      # entry still needs verification
    has_text: bool = False    # official text available in data/law_text/


class Explanation(BaseModel):
    what_it_says: str
    why_it_matters: str
    ask: str


class FlagOut(BaseModel):
    label: str
    label_text: str
    severity: int
    source: str
    message: str
    citations: list[Citation]
    explanation: Explanation
    evidence: str | None = None
    span: tuple[int, int] | None = None       # within the clause text shown
    doc_span: tuple[int, int] | None = None   # within the original document (for page highlights)
    verification_pending: bool = False
    verification_note: str | None = None
    money_at_stake: float | None = None


class NoteOut(BaseModel):
    phrase: str
    why: str
    span: tuple[int, int]


class ClauseOut(BaseModel):
    index: int
    number: str | None
    kind: str
    category: str
    text: str
    original_text: str | None = None
    source_language: str | None = None
    start: int
    end: int
    status: str               # "attention" | "noting" | "note" | "standard"
    flags: list[FlagOut] = []
    notes: list[NoteOut] = []
    needs_manual_review: bool = False


class KeyFacts(BaseModel):
    monthly_rent: float | None = None
    deposit: float | None = None
    deposit_months: float | None = None
    start_date: str | None = None
    end_date: str | None = None
    term_months: int | None = None
    lock_in_months: int | None = None
    tenant_notice_days: int | None = None
    landlord_notice_days: int | None = None
    escalation_pct: float | None = None
    renewal: str | None = None
    renewal_notice_days: int | None = None
    late_fee_annual_pct: float | None = None
    brokerage: float | None = None


class GateOut(BaseModel):
    status: str
    text: str
    reasons: list[tuple[str, str]]


class WhichLawCard(BaseModel):
    applies_line: str
    why_line: str
    still_applies: list[dict[str, str]] = []
    rent_source_note: str | None = None


class GapOut(BaseModel):
    id: str
    topic: str
    title: str
    status: str  # "not_found" | "partial" | "covered"
    status_note: str = ""
    why_it_matters: str
    ask: str
    see_also: list[Citation] = []
    review_required: bool = True


class MoneyLine(BaseModel):
    key: str
    label: str
    amount: float
    unit: str = "INR"  # "INR" | "months"
    formula: str = ""
    note: str = ""
    source_clause: int | None = None
    confidence: str = "confirmed"
    yearly_schedule: list[dict[str, float | int]] = []


class DateEvent(BaseModel):
    key: str
    title: str
    english_title: str
    date: str  # YYYY-MM-DD
    arithmetic: str
    rrule: str | None = None
    timezone: str = "Asia/Kolkata"


class MythCard(BaseModel):
    id: str
    claim: str
    verdict_text: str
    citations: list[Citation] = []
    verified_as_of: str = ""
    caveat: str = ""
    review_required: bool = True


class PriorityItem(BaseModel):
    rank: int
    title: str
    label_text: str
    severity: int
    clause_index: int | None = None
    number_involved: str = ""
    money_at_stake: float | None = None
    entry_id: str | None = None
    kind: str = "flag"  # "flag" | "gap"


class NegotiationItem(BaseModel):
    id: str
    template_id: str
    title: str
    clause_index: int | None = None
    clause_number: str | None = None
    source_label: str = ""
    ask_polite: str
    ask_firm: str
    suggested_clause: str
    fallback: str
    reason_line: str
    review_required: bool = True
    drafted_by: str = "assistant"
    tag: str = "draft wording"


class SafetyReceipt(BaseModel):
    model_name: str = ""
    runtime_location: str = "on this laptop"
    masking_counts: dict[str, int] = {}
    suggestions_generated: int = 0
    blocked_count: int = 0
    blocked_reason_counts: dict[str, int] = {}
    citations_shown: int = 0
    all_citations_resolve: bool = True
    quotes_verified: int = 0
    lawset_version: str = ""
    not_checked: list[str] = [
        "Other states' law",
        "Government exemption notifications",
        "Case law",
        "Stamp duty values",
        "Pages not supplied",
    ]


class Summary(BaseModel):
    attention: int
    attention_pending: int = 0
    noting: int
    standard: int
    notes: int
    gaps_count: int = 0


class Report(BaseModel):
    created_at: str
    language: str = "en"
    gate: GateOut
    which_law: WhichLawCard | None = None
    rent_conflict: dict | None = None
    confirm_items: list[dict] = []
    summary: Summary
    key_facts: KeyFacts
    clauses: list[ClauseOut]
    agreement_flags: list[FlagOut] = []
    gaps: list[GapOut] = []
    gaps_heading: str = "Not addressed in the text we read"
    gaps_note: str = "Pages may be missing if you did not add them all."
    money: list[MoneyLine] = []
    money_note: str = MONEY_NOTE
    dates: list[DateEvent] = []
    myths: list[MythCard] = []
    fact_sources: dict[str, int] = {}
    edited_facts: list[dict] = []
    priorities: list[PriorityItem] = []
    negotiation: list[NegotiationItem] = []
    en_clauses: list[dict] = []
    doc_type: str = "rental_agreement"
    doc_type_banner: str | None = None
    missing_pages_warnings: list[str] = []
    receipt: SafetyReceipt | None = None
    problems: list[str] = []
    analysed_on_translation: bool = False
    partial: bool = False
    mode: str = "full"
    degraded_reasons: list[str] = []
    degraded_banner: str | None = None
    disclaimer: str = DISCLAIMER
    notifications_note: str = NOTIFICATIONS_NOTE
    scope_note: str | None = None
    masking_counts: dict[str, int] = {}
    cloud_provider_used: bool = False
    model: dict = {}
    seconds: float = 0.0


def citation(entry_id: str) -> Citation:
    if entry_id.startswith("REF-"):
        r = default_refset().get(entry_id)
        return Citation(id=entry_id, kind="reference", title=r["pattern"] if r else entry_id)
    e = default_lawset().get(entry_id)
    if e is None:
        return Citation(id=entry_id, kind="law", title=entry_id)
    url = e["source_url"][0] if isinstance(e["source_url"], list) else e["source_url"]
    return Citation(id=entry_id, kind="law", title=f"{e['act']}, {e['section']}", source_url=url,
                    verify=bool(e.get("review_required")), has_text=(LAW_TEXT_DIR / f"{entry_id}.md").exists())


def label_text_for(label: str, citations: list[Citation]) -> tuple[str, bool]:
    pending = any(ci.verify for ci in citations)
    return (LABEL_TEXT_PENDING[label] if pending else LABEL_TEXT[label]), pending


def status_for(flags: list[FlagOut], notes: list[NoteOut]) -> str:
    if flags:
        return "attention" if max(f.severity for f in flags) >= 2 else "noting"
    return "note" if notes else "standard"


def build_which_law_card(gate_out: GateOut, rent_source: str, lawset=None) -> WhichLawCard:
    """Build the 'Which law protects me?' summary strictly from the gate result and law set."""
    ls = lawset or default_lawset()
    if gate_out.status == "applies":
        why_line = "The premises meet the Karnataka Rent Act's area, residential use, building age, and rent criteria."
    else:
        why_line = (
            "The Karnataka Rent Act excludes homes above a rent ceiling "
            "(Rs 3,500 in Part A areas or Rs 2,000 elsewhere) and buildings under 15 years old."
        )
    by_act: dict[str, list[str]] = {}
    for entry in ls.entries.values():
        if entry.get("authority_type") in ("binding_central_mandatory", "binding_central_default_rule"):
            by_act.setdefault(entry["act"], []).append(entry["section"])
    still_applies = [
        {"act": act, "sections": ", ".join(secs)}
        for act, secs in by_act.items()
    ]
    if rent_source == "typed":
        rent_note = "The applicability gate used the monthly rent you typed."
    elif rent_source == "agreement":
        rent_note = "The applicability gate used the monthly rent read from the agreement."
    else:
        rent_note = "No monthly rent was entered or read from the agreement."
    return WhichLawCard(
        applies_line=gate_out.text,
        why_line=why_line,
        still_applies=still_applies,
        rent_source_note=rent_note,
    )


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def build_priorities(
    clauses: list[ClauseOut],
    agreement_flags: list[FlagOut],
    gaps: list[GapOut] | None = None,
    limit: int = 3,
) -> list[PriorityItem]:
    """Deterministically rank top items by severity desc, money at stake desc, clause index asc."""
    ranked: list[tuple[tuple, PriorityItem]] = []
    for c in clauses:
        for f in c.flags:
            eid = f.citations[0].id if f.citations else ""
            stake = f.money_at_stake
            num_str = f"₹{round(stake):,}" if stake else ""
            key = (-f.severity, -(stake or 0.0), c.index, eid, f.message)
            ranked.append((key, PriorityItem(
                rank=0,
                title=f.message,
                label_text=f.label_text,
                severity=f.severity,
                clause_index=c.index,
                number_involved=num_str,
                money_at_stake=stake,
                entry_id=eid or None,
                kind="flag",
            )))
    for f in agreement_flags:
        eid = f.citations[0].id if f.citations else ""
        stake = f.money_at_stake
        num_str = f"₹{round(stake):,}" if stake else ""
        key = (-f.severity, -(stake or 0.0), 9999, eid, f.message)
        ranked.append((key, PriorityItem(
            rank=0,
            title=f.message,
            label_text=f.label_text,
            severity=f.severity,
            clause_index=None,
            number_involved=num_str,
            money_at_stake=stake,
            entry_id=eid or None,
            kind="flag",
        )))
    for idx, g in enumerate(gaps or []):
        key = (0, 0.0, 10000 + idx, g.id, g.title)
        ranked.append((key, PriorityItem(
            rank=0,
            title=g.title,
            label_text=g.status_note or "Not addressed",
            severity=0,
            clause_index=None,
            number_involved="",
            money_at_stake=None,
            entry_id=g.id,
            kind="gap",
        )))
    ranked.sort(key=lambda pair: pair[0])
    out: list[PriorityItem] = []
    for rank_idx, (_, item) in enumerate(ranked[:limit], 1):
        out.append(item.model_copy(update={"rank": rank_idx}))
    return out
