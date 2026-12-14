"""Shared data shapes for the pipeline."""
from dataclasses import dataclass, field
from enum import Enum


class GateStatus(str, Enum):
    APPLIES = "applies"
    LIKELY_NOT = "likely_does_not_apply"
    DOES_NOT_APPLY = "does_not_apply"
    UNCERTAIN = "uncertain"


@dataclass
class GateInput:
    """The three questions the user answers, plus the agreed rent from the agreement."""
    area: str                      # "bengaluru" | "other_corporation" | "city_municipal_council" | "other"
    monthly_rent: float | None
    completion_year: int | None    # approximate year the building was completed or fully rebuilt
    use: str = "residential"       # "residential" | "commercial" | "other_non_residential"
    plinth_area_sqm: float | None = None
    landlord_type: str = "private" # "private" | "government" | "local_authority" | "religious_or_charitable" | "wakf" | "cooperative_society" | "market_committee"
    current_year: int = 2026


@dataclass
class GateResult:
    status: GateStatus
    reasons: list[tuple[str, str]] = field(default_factory=list)  # (entry_id, plain reason)


@dataclass
class Terms:
    """Key terms extracted from the agreement. None means 'not found in the agreement'."""
    monthly_rent: float | None = None
    deposit: float | None = None
    term_months: int | None = None
    registered: bool | None = None
    tenant_notice_days: int | None = None
    landlord_notice_days: int | None = None
    late_fee_annual_pct: float | None = None
    brokerage: float | None = None
    holdover_rent_multiple: float | None = None
    exit_fixed_charge: float | None = None
    tenant_repair_items: list[str] = field(default_factory=list)  # e.g. ["structural", "wiring"]
    # Key facts (shown on the "agreement at a glance" card and used by the calendar)
    start_date: str | None = None            # ISO date
    end_date: str | None = None              # ISO date
    lock_in_months: int | None = None
    escalation_pct: float | None = None      # yearly or on-renewal increase
    renewal: str | None = None               # "automatic" | "by_mutual_consent" | "not_mentioned"
    renewal_notice_days: int | None = None   # notice needed to stop or ask for renewal
    rent_due_day: int | None = None          # day of month (1-31) rent is due


@dataclass
class Flag:
    label: str
    entry_ids: list[str]
    message: str
    category: str | None = None
    source: str = "rule"           # "rule" (deterministic) or "llm"
    clause_index: int | None = None
    evidence: str | None = None    # exact clause words the flag rests on (LLM flags)
    span: tuple[int, int] | None = None  # evidence offsets within the clause text
    explanation_hint: tuple[str, str, str] | None = None  # (what_it_says, why_it_matters, ask) from judge v2


@dataclass
class WordingNote:
    """Vague wording found in a clause. Makes no legal claim and is not validated against the law set."""
    phrase: str
    why: str
    clause_index: int
    start: int   # character offset within the clause text
    end: int
